import json

import pytest
from pathlib import Path

from shared.models.network_spec import NetworkSpec
from worker.deployment import run
from worker.deployment.deploy import DeployResult

SCENARIOS = Path(__file__).parents[2] / "shared/examples/scenarios"
S1_DATA = json.loads((SCENARIOS / "s1.json").read_text())
S1 = NetworkSpec.model_validate(S1_DATA)


def three_vms(data):
    """The same spec with core, gNB and UEs on their own VM."""
    data = json.loads(json.dumps(data))
    data["virtual_machines"] = [dict(data["virtual_machines"][0], id=i, name=i) for i in ("vm-1", "vm-2", "vm-3")]
    data["gnbs"][0]["vm_id"], data["ue_groups"][0]["vm_id"] = "vm-2", "vm-3"
    return NetworkSpec.model_validate(data)


S1_3VMS = three_vms(S1_DATA)
IPS = {"d1": "10.255.32.80", "d1-core": "10.255.32.60", "d1-gnb": "10.255.32.61", "d1-ue": "10.255.32.62"}


def fake_create(made):
    def create_vm(deployment_id, ssh_key):
        made.append(deployment_id)
        return 130 + len(made), IPS[deployment_id]
    return create_vm


def test_run_deployment(monkeypatch):
    monkeypatch.setenv("SND_SSH_KEY", "/secrets/snd_key")
    monkeypatch.setattr(run, "create_vm", fake_create([]))
    calls = []
    monkeypatch.setattr(run, "deploy", lambda spec, hosts, on_step, ssh_key:
                        calls.append((hosts, ssh_key)) or DeployResult("not_working", checks=[{"name": "ping"}]))
    steps = []

    result = run.run_deployment(S1, "d1", on_step=lambda *s: steps.append(s))

    # one VM for every role, the SND key, and the VM is returned (kept) even when the network doesn't work
    assert calls == [({"core": "10.255.32.80", "gnb": "10.255.32.80", "ue": "10.255.32.80"}, "/secrets/snd_key")]
    assert result == {"status": "not_working", "failed_step": None, "checks": [{"name": "ping"}],
                      "error_lines": [], "vms": [{"role": "all", "vmid": 131, "ip": "10.255.32.80"}]}
    assert steps == [("validate", "running"), ("validate", "succeeded"), ("vms", "running"), ("vms", "succeeded")]


def test_run_deployment_three_vms(monkeypatch):
    made, used = [], []
    monkeypatch.setattr(run, "create_vm", fake_create(made))
    monkeypatch.setattr(run, "deploy", lambda spec, hosts, on_step, ssh_key: used.append(hosts) or DeployResult("ok"))

    result = run.run_deployment(S1_3VMS, "d1")

    assert made == ["d1-core", "d1-gnb", "d1-ue"]  # one after another, named per role
    assert used == [{"core": "10.255.32.60", "gnb": "10.255.32.61", "ue": "10.255.32.62"}]
    assert [(vm["role"], vm["vmid"]) for vm in result["vms"]] == [("core", 131), ("gnb", 132), ("ue", 133)]


def test_run_deployment_vm_not_created(monkeypatch):
    def fail(deployment_id, ssh_key):
        raise TimeoutError("VM 130 has no IPv4 after 300 s")
    monkeypatch.setattr(run, "create_vm", fail)

    result = run.run_deployment(S1, "d1")

    assert result["status"] == "deploy_failed" and result["failed_step"] == "Create VM"
    assert result["error_lines"] == ["VM 130 has no IPv4 after 300 s"] and result["vms"] == []


def test_run_deployment_half_made_set_is_deleted(monkeypatch):
    made, deleted = [], []

    def create_vm(deployment_id, ssh_key):
        if deployment_id == "d1-ue":
            error = TimeoutError("VM 133 has no IPv4 after 300 s")
            error.left_vmid = 133  # create_vm couldn't delete it
            raise error
        return fake_create(made)(deployment_id, ssh_key)

    def delete_vm(vmid, deployment_id):
        if deployment_id == "d1-gnb":
            raise RuntimeError("Proxmox unreachable")
        deleted.append((vmid, deployment_id))

    monkeypatch.setattr(run, "create_vm", create_vm)
    monkeypatch.setattr(run, "delete_vm", delete_vm)

    result = run.run_deployment(S1_3VMS, "d1")

    # the UE VM failed: no network ran, so all go; the gNB and UE VMs couldn't be deleted, so they are returned
    assert deleted == [(131, "d1-core")]
    assert result["vms"] == [{"role": "gnb", "vmid": 132, "ip": IPS["d1-gnb"]}, {"role": "ue", "vmid": 133, "ip": None}]
    assert result["failed_step"] == "Create VM"
    assert result["error_lines"] == ["VM 133 has no IPv4 after 300 s", "could not delete VM 132: Proxmox unreachable"]


def test_run_deployment_deploy_crashes(monkeypatch):
    monkeypatch.setattr(run, "create_vm", fake_create([]))

    def crash(spec, hosts, on_step, ssh_key):
        raise RuntimeError("ansible-playbook not found")
    monkeypatch.setattr(run, "deploy", crash)

    result = run.run_deployment(S1, "d1")

    # the VM exists, so it must come back
    assert (result["status"], result["failed_step"], result["vms"]) == \
        ("deploy_failed", "Deploy", [{"role": "all", "vmid": 131, "ip": "10.255.32.80"}])
    assert result["error_lines"] == ["ansible-playbook not found"]


def test_run_deployment_on_step_crashes(monkeypatch):
    monkeypatch.setattr(run, "create_vm", fake_create([]))

    def broken_step(name, status):
        if (name, status) == ("vms", "succeeded"):  # the VM exists by then
            raise RuntimeError("database down")

    result = run.run_deployment(S1, "d1", on_step=broken_step)
    assert (result["status"], [vm["vmid"] for vm in result["vms"]]) == ("deploy_failed", [131])


def test_run_deployment_bad_spec_creates_no_vm(monkeypatch):
    monkeypatch.setattr(run, "create_vm", lambda *a, **kw: pytest.fail("must not create a VM"))
    spec = S1.model_copy(deep=True)
    spec.gnbs.append(spec.gnbs[0].model_copy(update={"id": "gnb-2"}))  # we deploy one gNB only

    steps = []
    with pytest.raises(ValueError):
        run.run_deployment(spec, "d1", on_step=lambda *s: steps.append(s))
    assert steps == [("validate", "running"), ("validate", "failed")]


def test_run_deployment_on_existing_vms(monkeypatch):
    monkeypatch.setattr(run, "create_vm", lambda *a, **kw: pytest.fail("must not create a VM"))
    monkeypatch.setattr(run, "vm_ip", lambda vmid, deployment_id: IPS[deployment_id])
    used = []
    monkeypatch.setattr(run, "deploy", lambda spec, hosts, on_step, ssh_key: used.append(hosts) or DeployResult("ok"))
    vms = [{"role": "core", "vmid": 131}, {"role": "gnb", "vmid": 132}, {"role": "ue", "vmid": 133}]

    result = run.run_deployment(S1_3VMS, "d1", vms=vms)

    assert used == [{"core": "10.255.32.60", "gnb": "10.255.32.61", "ue": "10.255.32.62"}]
    assert result["status"] == "ok" and [vm["vmid"] for vm in result["vms"]] == [131, 132, 133]

    # wrong roles for the spec (1 VM given, spec needs 3): refused, the VM still the caller's
    result = run.run_deployment(S1_3VMS, "d1", vms=[{"role": "all", "vmid": 130}])
    assert (result["failed_step"], result["vms"]) == ("Find VM", [{"role": "all", "vmid": 130, "ip": None}])

    # not ours / not there: refused before deploying
    def refuse(vmid, deployment_id):
        raise PermissionError("VM 999 (someone-elses-vm, pool other) is not an SND VM")
    monkeypatch.setattr(run, "vm_ip", refuse)
    result = run.run_deployment(S1, "d1", vms=[{"role": "all", "vmid": 999}])
    assert (result["status"], result["failed_step"], result["vms"][0]["vmid"]) == ("deploy_failed", "Find VM", 999)
