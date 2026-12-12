"""Create and delete SND VMs on the ATNoG Proxmox (cluster Flux).

Every VM is a full clone of the SND template, in our pool, on one node.
Node, template, pool, storage and login come from the shared PROXMOX_* settings
(shared/config/proxmox.py, docs/proxmox.md), read from the git-ignored .env at the repo root.
"""

import re
import subprocess
import time
from urllib.parse import quote, unquote

from proxmoxer import ProxmoxAPI
from proxmoxer.core import ResourceException
from requests.exceptions import ConnectionError as NetworkDown, Timeout as NetworkTimeout

from shared.config.proxmox import ProxmoxSettings, load_proxmox_settings
from worker.deployment.settings import ENV_FILE

# The link to Proxmox (VPN) can drop for a moment; while waiting, that is "not yet", not a failure.
NETWORK_ERRORS = (NetworkDown, NetworkTimeout)

DEPLOYMENT_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,58}$")  # fits a Proxmox VM name after "snd-"


def vm_name(deployment_id) -> str:
    """The VM's name: snd-<deployment id>. Proxmox reuses VM ids; the name tells whose VM it is."""
    deployment_id = str(deployment_id)
    if not DEPLOYMENT_ID.match(deployment_id):
        raise ValueError(f"bad deployment id {deployment_id!r}")
    return f"snd-{deployment_id}"


def connect(settings: ProxmoxSettings) -> ProxmoxAPI:
    # The cluster signs its HTTPS certificate with its own CA: give that file, or the default check.
    verify = str(settings.ca_file) if settings.ca_file else settings.verify_tls
    common = dict(port=settings.host.port, verify_ssl=verify, timeout=settings.timeout)
    if settings.auth_method == "token":
        # Proxmox writes a token ID as user@realm!name; proxmoxer wants the two parts apart.
        user, _, name = settings.token_name.partition("!")
        return ProxmoxAPI(settings.host.host, user=user, token_name=name,
                          token_value=settings.token_value.get_secret_value(), **common)
    return ProxmoxAPI(settings.host.host, user=settings.username,
                      password=settings.password.get_secret_value(), **common)


def _wait_task(node, upid: str, timeout: float) -> None:
    """Proxmox runs clone/start as background tasks; wait until this one ends well."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            task = node.tasks(upid).status.get()
        except NETWORK_ERRORS:
            time.sleep(2)
            continue
        if task["status"] == "stopped":
            if task.get("exitstatus") != "OK":
                raise RuntimeError(f"Proxmox task failed: {task.get('exitstatus')}")
            return
        time.sleep(2)
    raise TimeoutError(f"Proxmox task still running after {timeout:.0f} s")


def _wait_ip(node, vmid: int, timeout: float) -> str:
    """Ask the guest agent inside the VM for the IPv4 of its main network card (net0).

    The card is matched by MAC: the VM also has Open5GS's ogstun interfaces, which must never be picked.
    """
    mac = None
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if mac is None:  # net0 looks like "virtio=BC:24:11:2A:3B:4C,bridge=vmbr9"
                mac = node.qemu(vmid).config.get()["net0"].split(",")[0].split("=")[1].lower()
            for iface in node.qemu(vmid).agent("network-get-interfaces").get()["result"]:
                if iface.get("hardware-address", "").lower() != mac:
                    continue
                for addr in iface.get("ip-addresses", []):
                    if addr["ip-address-type"] == "ipv4":
                        return addr["ip-address"]
        except (ResourceException, *NETWORK_ERRORS):
            pass  # agent not running yet, or the link to Proxmox dropped for a moment
        time.sleep(3)
    raise TimeoutError(f"VM {vmid} has no IPv4 on its main network card after {timeout:.0f} s")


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
        try:
            # ConnectTimeout only covers connecting; timeout= also stops an ssh that hangs after that
            r = subprocess.run(["ssh", *key, "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
                                "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null",
                                f"atnoguser@{ip}", "true"], capture_output=True, timeout=20)
            if r.returncode == 0:
                return
        except subprocess.TimeoutExpired:
            pass
        time.sleep(5)
    raise TimeoutError(f"VM at {ip} has an IP but SSH never answered in {timeout:.0f} s")


def create_vm(deployment_id, px: ProxmoxAPI | None = None, ssh_key: str | None = None,
              settings: ProxmoxSettings | None = None) -> tuple[int, str]:
    """Clone the SND template as snd-<deployment_id>, start it and wait until SSH works. Returns (vmid, ip).

    ssh_key: path to SND's private key; its .pub is added to the VM, and the SSH wait uses it.
    """
    name = vm_name(deployment_id)
    settings = settings or load_proxmox_settings(ENV_FILE)
    if settings.bridge:  # clones keep the template's bridge; changing it isn't needed yet
        raise ValueError("PROXMOX_BRIDGE is set, but create_vm only keeps the template's bridge")
    pubkey = None
    if ssh_key:  # read it now: a missing key must fail before a VM exists
        with open(f"{ssh_key}.pub") as f:
            pubkey = f.read().strip()
    px = px or connect(settings)
    node = px.nodes(settings.node)
    vmid = int(px.cluster.nextid.get())
    try:
        # Inside the try: if the link drops after Proxmox accepted the clone, the clone exists and must be deleted.
        # Not retried: a second clone.post could make a second VM.
        upid = node.qemu(settings.template_id).clone.post(newid=vmid, name=name, pool=settings.pool, full=1,
                                                         storage=settings.storage)
        _wait_task(node, upid, timeout=900)  # full clone copies the whole disk
        # No package upgrade on first boot: it restarts the network mid-deploy (new IP) and changes versions.
        node.qemu(vmid).config.put(ciupgrade=0)
        if pubkey:  # before the first boot: cloud-init only reads the keys then
            _add_ssh_key(node, vmid, pubkey)
        _wait_task(node, node.qemu(vmid).status.start.post(), timeout=120)
        ip = _wait_ip(node, vmid, timeout=300)
        _wait_ssh(ip, timeout=300, key_file=ssh_key)
    except Exception as e:
        # A half-made VM is useless, and the caller never gets its vmid. If another deploy got the
        # same vmid at the same moment, the name check leaves that VM alone.
        try:
            delete_vm(vmid, deployment_id, px, settings)
        except Exception as cleanup:  # keep the real cause; say which VM may be left behind
            e.left_vmid = vmid  # run_deployment returns it, so it can be deleted later
            e.add_note(f"could not delete VM {vmid} ({name}): {cleanup}")
        raise
    return vmid, ip


def _snd_vm(px: ProxmoxAPI, settings: ProxmoxSettings, vmid: int, deployment_id) -> dict | None:
    """The deployment's VM as Proxmox lists it; None if vmid is gone or now belongs to someone else
    (Proxmox reuses ids, so a VM with another name is not this deployment's VM).

    The nodes are shared with other projects: a VM with our name outside our pool is refused.
    """
    name = vm_name(deployment_id)
    vm = next((r for r in px.cluster.resources.get(type="vm") if int(r["vmid"]) == vmid), None)
    if vm is None or vm.get("name") != name:
        return None
    if vmid == settings.template_id or vm.get("template") or vm.get("pool") != settings.pool:
        raise PermissionError(f"VM {vmid} ({name}, pool {vm.get('pool')}) is not an SND VM")
    return vm


def vm_ip(vmid: int, deployment_id, px: ProxmoxAPI | None = None,
          settings: ProxmoxSettings | None = None) -> str:
    """IP of the deployment's running VM (e.g. to deploy again on it)."""
    settings = settings or load_proxmox_settings(ENV_FILE)
    px = px or connect(settings)
    vm = _snd_vm(px, settings, vmid, deployment_id)
    if vm is None:
        raise LookupError(f"VM {vmid} is not {vm_name(deployment_id)} (gone or reused)")
    if vm.get("status") != "running":
        raise RuntimeError(f"VM {vmid} is not running")
    return _wait_ip(px.nodes(vm["node"]), vmid, timeout=30)


def delete_vm(vmid: int, deployment_id, px: ProxmoxAPI | None = None,
              settings: ProxmoxSettings | None = None) -> None:
    """Stop and remove the deployment's VM. Refuses anything outside our pool (see _snd_vm).

    Already gone, or vmid reused by another VM: nothing to do (safe to call twice, or late).
    """
    settings = settings or load_proxmox_settings(ENV_FILE)
    px = px or connect(settings)
    vm = _snd_vm(px, settings, vmid, deployment_id)
    if vm is None:
        return
    node = px.nodes(vm["node"])
    if vm.get("status") == "running":
        _wait_task(node, node.qemu(vmid).status.stop.post(), timeout=120)
    _wait_task(node, node.qemu(vmid).delete(**{"purge": 1, "destroy-unreferenced-disks": 1}), timeout=300)
