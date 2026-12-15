from unittest.mock import MagicMock

import pytest

from shared.config.proxmox import ProxmoxSettings
from worker.deployment import proxmox

SETTINGS = dict(host="https://flux-node1.av.it.pt:8006", node="flux-node5", pool="pei-smart-networks",
                storage="performance", template_id=123, auth_method="token",
                token_name="mariosantos@av.it.pt!snd", token_value="secret")


def settings(**changes):
    return ProxmoxSettings(**{**SETTINGS, **changes})


def fake_proxmox(clone_status="OK"):
    """A fake Proxmox: next free id 130, tasks end with clone_status, guest agent reports lo, ogstun, eth0 (net0)."""
    px = MagicMock()
    px.cluster.nextid.get.return_value = "130"
    node = px.nodes.return_value
    node.qemu.return_value.clone.post.return_value = "UPID:clone"
    node.qemu.return_value.status.start.post.return_value = "UPID:start"
    node.tasks.return_value.status.get.return_value = {"status": "stopped", "exitstatus": clone_status}
    node.qemu.return_value.config.get.return_value = {"net0": "virtio=BC:24:11:00:00:01,bridge=vmbr9"}
    node.qemu.return_value.agent.return_value.get.return_value = {"result": [
        {"name": "lo", "hardware-address": "00:00:00:00:00:00",
         "ip-addresses": [{"ip-address-type": "ipv4", "ip-address": "127.0.0.1"}]},
        {"name": "ogstun", "ip-addresses": [{"ip-address-type": "ipv4", "ip-address": "192.168.100.1"}]},
        {"name": "eth0", "hardware-address": "bc:24:11:00:00:01",
         "ip-addresses": [{"ip-address-type": "ipv6", "ip-address": "fe80::1"},
                          {"ip-address-type": "ipv4", "ip-address": "10.255.32.80"}]},
    ]}
    return px, node


def test_create_vm(monkeypatch):
    monkeypatch.setattr(proxmox.time, "sleep", lambda s: None)
    # SSH refuses twice (cloud-init still running), then lets us in
    ssh_codes = iter([255, 255, 0] + [0] * 10)
    ssh_calls = []
    monkeypatch.setattr(proxmox.subprocess, "run",
                        lambda cmd, **kw: ssh_calls.append(cmd) or MagicMock(returncode=next(ssh_codes)))

    # full clone of the template into our pool, then the IP of net0's card (not lo, not ogstun, not IPv6)
    px, node = fake_proxmox()
    assert proxmox.create_vm("test-1", px, settings=settings()) == (130, "10.255.32.80")
    px.nodes.assert_called_with("flux-node5")
    node.qemu.assert_any_call(123)
    node.qemu.return_value.clone.post.assert_called_once_with(
        newid=130, name="snd-test-1", pool="pei-smart-networks", full=1, storage="performance")
    # no package upgrade on first boot (it restarts the network and the VM gets a new IP)
    node.qemu.return_value.config.put.assert_called_once_with(ciupgrade=0)
    assert len(ssh_calls) == 3 and ssh_calls[-1][-2:] == ["atnoguser@10.255.32.80", "true"]

    # a failed clone stops here
    px, _ = fake_proxmox(clone_status="permission denied")
    with pytest.raises(RuntimeError, match="permission denied"):
        proxmox.create_vm("test-1", px, settings=settings())

    # the deployment id must be safe in a VM name
    with pytest.raises(ValueError):
        proxmox.create_vm("../x", px, settings=settings())

    # a bridge override is refused, not silently ignored
    with pytest.raises(ValueError, match="BRIDGE"):
        proxmox.create_vm("test-1", px, settings=settings(bridge="vmbr0"))


def test_create_vm_keeps_the_error_when_cleanup_fails():
    px, _ = fake_proxmox(clone_status="clone timed out")
    px.cluster.resources.get.side_effect = RuntimeError("VM is locked (clone)")

    with pytest.raises(RuntimeError, match="clone timed out") as err:
        proxmox.create_vm("test-1", px, settings=settings())
    assert err.value.__notes__ == ["could not delete VM 130 (snd-test-1): VM is locked (clone)"]
    assert err.value.left_vmid == 130


def test_create_vm_adds_snd_key(monkeypatch, tmp_path):
    monkeypatch.setattr(proxmox.time, "sleep", lambda s: None)
    ssh_calls = []
    monkeypatch.setattr(proxmox.subprocess, "run",
                        lambda cmd, **kw: ssh_calls.append(cmd) or MagicMock(returncode=0))
    key = tmp_path / "snd_key"
    (tmp_path / "snd_key.pub").write_text("ssh-ed25519 BBBB snd-worker\n")

    px, node = fake_proxmox()
    vm = node.qemu.return_value
    vm.config.get.return_value = {"net0": "virtio=BC:24:11:00:00:01,bridge=vmbr9",
                                  "sshkeys": "ssh-ed25519%20AAAA%20mario%40laptop"}  # template's key, URL-encoded
    order = []
    vm.config.put.side_effect = lambda **kw: order.append(next(iter(kw)))
    vm.status.start.post.side_effect = lambda: order.append("start") or "UPID:start"

    proxmox.create_vm("test-1", px, ssh_key=str(key), settings=settings())

    # existing key kept, ours added, stored URL-encoded, before the first boot
    sent = vm.config.put.call_args.kwargs["sshkeys"]
    assert proxmox.unquote(sent) == "ssh-ed25519 AAAA mario@laptop\nssh-ed25519 BBBB snd-worker"
    assert order == ["ciupgrade", "sshkeys", "start"]
    # the SSH wait logs in with the SND key
    assert ["-i", str(key)] == ssh_calls[0][1:3]


def test_delete_vm(monkeypatch):
    monkeypatch.setattr(proxmox.time, "sleep", lambda s: None)
    ours = {"vmid": 136, "name": "snd-d1", "pool": "pei-smart-networks", "node": "flux-node5",
            "status": "running", "template": 0}

    # ours and running: stop, then remove with its disks
    px, node = fake_proxmox()
    px.cluster.resources.get.return_value = [ours]
    proxmox.delete_vm(136, "d1", px, settings=settings())
    node.qemu.return_value.status.stop.post.assert_called_once()
    node.qemu.return_value.delete.assert_called_once_with(purge=1, **{"destroy-unreferenced-disks": 1})

    # our name but the template or another pool: refused
    for other in ({**ours, "vmid": 123, "template": 1}, {**ours, "pool": "another-project"}):
        px, node = fake_proxmox()
        px.cluster.resources.get.return_value = [other]
        with pytest.raises(PermissionError):
            proxmox.delete_vm(other["vmid"], "d1", px, settings=settings())
        node.qemu.return_value.delete.assert_not_called()

    # already gone, or the id now belongs to another deployment / project: left alone
    for now in ([], [{**ours, "name": "snd-d2"}], [{**ours, "name": "someone-elses-vm"}]):
        px, node = fake_proxmox()
        px.cluster.resources.get.return_value = now
        proxmox.delete_vm(136, "d1", px, settings=settings())
        node.qemu.return_value.delete.assert_not_called()


def test_connect(monkeypatch):
    calls = []
    monkeypatch.setattr(proxmox, "ProxmoxAPI", lambda host, **kw: calls.append((host, kw)))

    # token ID user@realm!name is split for proxmoxer; CA file used for the HTTPS check
    proxmox.connect(settings(ca_file="/keys/pve-root-ca.pem"))
    host, kw = calls[-1]
    assert (host, kw["port"], kw["user"], kw["token_name"]) == ("flux-node1.av.it.pt", 8006, "mariosantos@av.it.pt", "snd")
    assert kw["token_value"] == "secret" and kw["verify_ssl"] == "/keys/pve-root-ca.pem"
    assert "password" not in kw

    # password login
    proxmox.connect(settings(auth_method="password", username="mariosantos@av.it.pt", password="it-password"))
    host, kw = calls[-1]
    assert (kw["user"], kw["password"], kw["verify_ssl"]) == ("mariosantos@av.it.pt", "it-password", True)


def test_create_vm_deletes_clone_it_cannot_reach(monkeypatch):
    monkeypatch.setattr(proxmox.time, "sleep", lambda s: None)
    px, _ = fake_proxmox()
    monkeypatch.setattr(proxmox, "_wait_ip", lambda *a, **kw: (_ for _ in ()).throw(TimeoutError("no IPv4")))
    deleted = []
    monkeypatch.setattr(proxmox, "delete_vm", lambda vmid, dep, *a: deleted.append((vmid, dep)))

    with pytest.raises(TimeoutError):
        proxmox.create_vm("test-1", px, settings=settings())
    assert deleted == [(130, "test-1")]


def test_create_vm_deletes_clone_when_link_drops_on_clone(monkeypatch):
    # Proxmox may have accepted the clone before the link dropped: the VM must not be left behind
    px, node = fake_proxmox()
    node.qemu.return_value.clone.post.side_effect = proxmox.NetworkDown("connection reset")
    deleted = []
    monkeypatch.setattr(proxmox, "delete_vm", lambda vmid, dep, *a: deleted.append((vmid, dep)))

    with pytest.raises(proxmox.NetworkDown):
        proxmox.create_vm("test-1", px, settings=settings())
    assert deleted == [(130, "test-1")]


def test_create_vm_waits_survive_a_dropped_link(monkeypatch):
    monkeypatch.setattr(proxmox.time, "sleep", lambda s: None)
    monkeypatch.setattr(proxmox.subprocess, "run", lambda cmd, **kw: MagicMock(returncode=0))
    px, node = fake_proxmox()
    task = node.tasks.return_value.status.get
    task.side_effect = [proxmox.NetworkTimeout("read timed out"), task.return_value, task.return_value]
    agent = node.qemu.return_value.agent.return_value.get
    agent.side_effect = [proxmox.NetworkDown("connection reset"), agent.return_value]

    assert proxmox.create_vm("test-1", px, settings=settings()) == (130, "10.255.32.80")


def test_vm_ip():
    ours = {"vmid": 130, "name": "snd-d1", "pool": "pei-smart-networks", "node": "flux-node5",
            "status": "running", "template": 0}
    px, _ = fake_proxmox()

    px.cluster.resources.get.return_value = [ours]
    assert proxmox.vm_ip(130, "d1", px, settings=settings()) == "10.255.32.80"

    px.cluster.resources.get.return_value = [{**ours, "pool": "another-project"}]
    with pytest.raises(PermissionError):
        proxmox.vm_ip(130, "d1", px, settings=settings())

    px.cluster.resources.get.return_value = [{**ours, "status": "stopped"}]
    with pytest.raises(RuntimeError, match="not running"):
        proxmox.vm_ip(130, "d1", px, settings=settings())

    # gone, or the id reused by another deployment
    for now in ([], [{**ours, "name": "snd-d2"}]):
        px.cluster.resources.get.return_value = now
        with pytest.raises(LookupError):
            proxmox.vm_ip(130, "d1", px, settings=settings())


def test_create_vm_missing_key_fails_before_clone(tmp_path):
    px, node = fake_proxmox()
    with pytest.raises(FileNotFoundError):
        proxmox.create_vm("test-1", px, ssh_key=str(tmp_path / "no_key"), settings=settings())
    node.qemu.return_value.clone.post.assert_not_called()


def test_wait_ssh_survives_a_hanging_ssh(monkeypatch):
    monkeypatch.setattr(proxmox.time, "sleep", lambda s: None)
    calls = []

    def run(cmd, **kw):
        calls.append(kw["timeout"])
        if len(calls) == 1:
            raise proxmox.subprocess.TimeoutExpired(cmd, kw["timeout"])
        return MagicMock(returncode=0)
    monkeypatch.setattr(proxmox.subprocess, "run", run)

    proxmox._wait_ssh("10.255.32.80", timeout=60)
    assert len(calls) == 2 and calls[0] > 0
