"""Create and delete SND VMs on the ATNoG Proxmox (cluster Flux).

Every VM is a full clone of the SND template, in our pool, on one node.
Login comes from environment variables, never from the repo:
  PVE_HOST (default flux-node1.av.it.pt, any Flux node answers), PVE_USER (user@realm),
  then either PVE_TOKEN_NAME + PVE_TOKEN_VALUE (API token, preferred) or PVE_PASSWORD
  PVE_CA_FILE: the cluster's own CA (pve-root-ca.pem); the HTTPS certificate is signed by it, not by a public CA.
"""

import os
import subprocess
import time
from urllib.parse import quote, unquote

from proxmoxer import ProxmoxAPI
from proxmoxer.core import ResourceException

NODE = "flux-node5"
TEMPLATE_ID = 123  # snd-template: Ubuntu 24.04 + Open5GS + UERANSIM
POOL = "pei-smart-networks"
STORAGE = "performance"
NAME_PREFIX = "snd-"  # every VM we create starts with this


def connect() -> ProxmoxAPI:
    # Certificate check always on; only PVE_VERIFY_SSL=0 turns it off, on purpose.
    verify = os.environ.get("PVE_CA_FILE") or os.environ.get("PVE_VERIFY_SSL", "1") != "0"
    host, user = os.environ.get("PVE_HOST", "flux-node1.av.it.pt"), os.environ["PVE_USER"]
    if os.environ.get("PVE_TOKEN_NAME"):  # token: the IT password never leaves the user's own machine
        return ProxmoxAPI(host, user=user, token_name=os.environ["PVE_TOKEN_NAME"],
                          token_value=os.environ["PVE_TOKEN_VALUE"], verify_ssl=verify)
    return ProxmoxAPI(host, user=user, password=os.environ["PVE_PASSWORD"], verify_ssl=verify)


def _wait_task(node, upid: str, timeout: float) -> None:
    """Proxmox runs clone/start as background tasks; wait until this one ends well."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        task = node.tasks(upid).status.get()
        if task["status"] == "stopped":
            if task.get("exitstatus") != "OK":
                raise RuntimeError(f"Proxmox task failed: {task.get('exitstatus')}")
            return
        time.sleep(2)
    raise TimeoutError(f"Proxmox task still running after {timeout:.0f} s")


def _wait_ip(node, vmid: int, timeout: float) -> str:
    """Ask the guest agent inside the VM for its IPv4 (it answers once the VM has booted)."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            for iface in node.qemu(vmid).agent("network-get-interfaces").get()["result"]:
                for addr in iface.get("ip-addresses", []):
                    ip = addr["ip-address"]
                    if addr["ip-address-type"] == "ipv4" and not ip.startswith("127."):
                        return ip
        except ResourceException:
            pass  # agent not running yet
        time.sleep(3)
    raise TimeoutError(f"VM {vmid} has no IPv4 after {timeout:.0f} s")


def _add_ssh_key(node, vmid: int, pubkey: str) -> None:
    """Add our public key to the clone's cloud-init keys, keeping the ones already there.

    Proxmox stores the key list URL-encoded; cloud-init writes it into the VM on first boot.
    """
    keys = unquote(node.qemu(vmid).config.get().get("sshkeys", "")).splitlines()
    if pubkey not in keys:
        keys.append(pubkey)
    node.qemu(vmid).config.put(sshkeys=quote("\n".join(keys), safe=""))


def _wait_ssh(ip: str, timeout: float, key_file: str | None = None) -> None:
    """The IP comes before cloud-init has finished; wait until we can really log in over SSH."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        # "true" does nothing: a 0 exit code only proves we got in. Each clone has new host keys
        # and IPs get reused, so don't check or store them (Ansible does the same).
        key = ["-i", key_file] if key_file else []
        r = subprocess.run(["ssh", *key, "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
                            "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null",
                            f"atnoguser@{ip}", "true"], capture_output=True)
        if r.returncode == 0:
            return
        time.sleep(5)
    raise TimeoutError(f"VM at {ip} has an IP but SSH never answered in {timeout:.0f} s")


def create_vm(name: str, px: ProxmoxAPI | None = None, ssh_key: str | None = None) -> tuple[int, str]:
    """Clone the SND template, start it and wait until SSH works. Returns (vmid, ip).

    ssh_key: path to SND's private key; its .pub is added to the VM, and the SSH wait uses it.
    """
    if not name.startswith(NAME_PREFIX):
        raise ValueError(f"VM name must start with {NAME_PREFIX!r}")
    px = px or connect()
    node = px.nodes(NODE)
    vmid = int(px.cluster.nextid.get())
    upid = node.qemu(TEMPLATE_ID).clone.post(newid=vmid, name=name, pool=POOL, full=1, storage=STORAGE)
    _wait_task(node, upid, timeout=900)  # full clone copies the whole disk
    if ssh_key:  # before the first boot: cloud-init only reads the keys then
        with open(f"{ssh_key}.pub") as f:
            _add_ssh_key(node, vmid, f.read().strip())
    _wait_task(node, node.qemu(vmid).status.start.post(), timeout=120)
    ip = _wait_ip(node, vmid, timeout=300)
    _wait_ssh(ip, timeout=300, key_file=ssh_key)
    return vmid, ip


def delete_vm(vmid: int, px: ProxmoxAPI | None = None) -> None:
    """Stop and remove one SND VM. Refuses anything that isn't ours: the nodes are shared with other projects.

    A VM that is already gone is fine (safe to call twice, e.g. when cleaning up after a failure).
    """
    px = px or connect()
    vm = next((r for r in px.cluster.resources.get(type="vm") if int(r["vmid"]) == vmid), None)
    if vm is None:
        return
    if vmid == TEMPLATE_ID or vm.get("template") or vm.get("pool") != POOL \
            or not str(vm.get("name", "")).startswith(NAME_PREFIX):
        raise PermissionError(f"VM {vmid} ({vm.get('name')}, pool {vm.get('pool')}) is not an SND VM; not deleting")

    node = px.nodes(vm["node"])
    if vm.get("status") == "running":
        _wait_task(node, node.qemu(vmid).status.stop.post(), timeout=120)
    _wait_task(node, node.qemu(vmid).delete(**{"purge": 1, "destroy-unreferenced-disks": 1}), timeout=300)
