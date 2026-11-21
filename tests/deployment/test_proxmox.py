from unittest.mock import MagicMock

import pytest

from worker.deployment import proxmox


def fake_proxmox(clone_status="OK"):
    """A fake Proxmox: next free id 130, tasks end with clone_status, guest agent reports lo + eth0."""
    px = MagicMock()
    px.cluster.nextid.get.return_value = "130"
    node = px.nodes.return_value
    node.qemu.return_value.clone.post.return_value = "UPID:clone"
    node.qemu.return_value.status.start.post.return_value = "UPID:start"
    node.tasks.return_value.status.get.return_value = {"status": "stopped", "exitstatus": clone_status}
    node.qemu.return_value.agent.return_value.get.return_value = {"result": [
        {"name": "lo", "ip-addresses": [{"ip-address-type": "ipv4", "ip-address": "127.0.0.1"}]},
        {"name": "eth0", "ip-addresses": [{"ip-address-type": "ipv6", "ip-address": "fe80::1"},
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

    # full clone of the template into our pool, then the VM's real IP (not lo, not IPv6)
    px, node = fake_proxmox()
    assert proxmox.create_vm("snd-test-1", px) == (130, "10.255.32.80")
    px.nodes.assert_called_with("flux-node5")
    node.qemu.assert_any_call(123)
    node.qemu.return_value.clone.post.assert_called_once_with(
        newid=130, name="snd-test-1", pool="pei-smart-networks", full=1, storage="performance")
    assert len(ssh_calls) == 3 and ssh_calls[-1][-2:] == ["atnoguser@10.255.32.80", "true"]

    # a failed clone stops here
    px, _ = fake_proxmox(clone_status="permission denied")
    with pytest.raises(RuntimeError, match="permission denied"):
        proxmox.create_vm("snd-test-1", px)

    # only names we own
    with pytest.raises(ValueError):
        proxmox.create_vm("someone-elses-vm", px)


def test_delete_vm(monkeypatch):
    monkeypatch.setattr(proxmox.time, "sleep", lambda s: None)
    ours = {"vmid": 136, "name": "snd-api-test", "pool": "pei-smart-networks", "node": "flux-node5",
            "status": "running", "template": 0}

    # ours and running: stop, then remove with its disks
    px, node = fake_proxmox()
    px.cluster.resources.get.return_value = [ours]
    proxmox.delete_vm(136, px)
    node.qemu.return_value.status.stop.post.assert_called_once()
    node.qemu.return_value.delete.assert_called_once_with(purge=1, **{"destroy-unreferenced-disks": 1})

    # never the template, another pool or a name without snd-
    for other in ({**ours, "vmid": 123, "name": "snd-template", "template": 1},
                  {**ours, "pool": "another-project"},
                  {**ours, "name": "someone-elses-vm"}):
        px, node = fake_proxmox()
        px.cluster.resources.get.return_value = [other]
        with pytest.raises(PermissionError):
            proxmox.delete_vm(other["vmid"], px)
        node.qemu.return_value.delete.assert_not_called()

    # already gone: nothing to do
    px, node = fake_proxmox()
    px.cluster.resources.get.return_value = []
    proxmox.delete_vm(136, px)
    node.qemu.return_value.delete.assert_not_called()
