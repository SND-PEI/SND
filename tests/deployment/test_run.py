import json

import pytest
from pathlib import Path

from shared.models.network_spec import NetworkSpec
from worker.deployment import run
from worker.deployment.deploy import DeployResult

S1 = NetworkSpec.model_validate(json.loads(Path("shared/examples/scenarios/s1.json").read_text()))


def test_run_deployment(monkeypatch):
    monkeypatch.setenv("SND_SSH_KEY", "/secrets/snd_key")
    monkeypatch.setattr(run, "create_vm", lambda name, ssh_key: (130, "10.255.32.80"))
    calls = []
    monkeypatch.setattr(run, "deploy", lambda spec, hosts, on_step, ssh_key:
                        calls.append((hosts, ssh_key)) or DeployResult("not_working", checks=[{"name": "ping"}]))
    steps = []

    result = run.run_deployment(S1, on_step=lambda *s: steps.append(s))

    # one VM for every role, the SND key, and the VM is returned (kept) even when the network doesn't work
    assert calls == [({"core": "10.255.32.80", "gnb": "10.255.32.80", "ue": "10.255.32.80"}, "/secrets/snd_key")]
    assert result == {"status": "not_working", "failed_step": None, "checks": [{"name": "ping"}],
                      "error_lines": [], "vmid": 130, "ip": "10.255.32.80"}
    assert steps == [("Create VM", "running"), ("Create VM", "succeeded")]


def test_run_deployment_vm_not_created(monkeypatch):
    def fail(name, ssh_key):
        raise TimeoutError("VM 130 has no IPv4 after 300 s")
    monkeypatch.setattr(run, "create_vm", fail)

    result = run.run_deployment(S1)

    assert result["status"] == "deploy_failed" and result["failed_step"] == "Create VM"
    assert result["error_lines"] == ["VM 130 has no IPv4 after 300 s"] and result["vmid"] is None


def test_run_deployment_deploy_crashes(monkeypatch):
    monkeypatch.setattr(run, "create_vm", lambda name, ssh_key: (130, "10.255.32.80"))

    def crash(spec, hosts, on_step, ssh_key):
        raise RuntimeError("ansible-playbook not found")
    monkeypatch.setattr(run, "deploy", crash)

    result = run.run_deployment(S1)

    # the VM exists, so its vmid must come back
    assert (result["status"], result["vmid"], result["ip"]) == ("deploy_failed", 130, "10.255.32.80")
    assert result["error_lines"] == ["ansible-playbook not found"]


def test_run_deployment_on_existing_vm(monkeypatch):
    monkeypatch.setattr(run, "create_vm", lambda *a, **kw: pytest.fail("must not create a VM"))
    monkeypatch.setattr(run, "vm_ip", lambda vmid: "10.255.32.80")
    used = []
    monkeypatch.setattr(run, "deploy", lambda spec, hosts, on_step, ssh_key: used.append(hosts) or DeployResult("ok"))

    result = run.run_deployment(S1, vmid=130)

    assert used[0]["core"] == "10.255.32.80" and (result["status"], result["vmid"]) == ("ok", 130)

    # not ours / not there: refused before deploying
    def refuse(vmid):
        raise PermissionError("VM 999 (someone-elses-vm, pool other) is not an SND VM")
    monkeypatch.setattr(run, "vm_ip", refuse)
    result = run.run_deployment(S1, vmid=999)
    assert (result["status"], result["failed_step"], result["vmid"]) == ("deploy_failed", "Find VM", 999)
