import json
from types import SimpleNamespace

import pytest

import yaml

from worker.deployment import deploy as deploy_module
from worker.deployment.deploy import ANSIBLE_DIR, CHECK_TASK, PHASES, _inventory, _Phases, _result

ONE_VM = {"core": "10.0.0.5", "gnb": "10.0.0.5", "ue": "10.0.0.5"}


def test_inventory():
    inv = _inventory(ONE_VM, ssh_key="/secrets/snd_key")

    # one VM = the same address in every role's group
    assert all(f"[{role}]\n10.0.0.5\n" in inv for role in ("core", "gnb", "ue"))
    assert "ansible_user=atnoguser" in inv
    assert "ansible_ssh_private_key_file=/secrets/snd_key" in inv
    assert "private_key" not in _inventory(ONE_VM)
    with pytest.raises(ValueError):
        _inventory({"core": "10.0.0.5"})


def ok_event(task, res=None):
    return {"event": "runner_on_ok", "event_data": {"task": task, "res": res or {}}}


def check_event(ok, checks):
    report = {"ok": ok, "checks": checks, "error_lines": []}
    return ok_event(CHECK_TASK, {"stdout": json.dumps(report)})


def failed_event(task, ignored=False, **res):
    return {"event": "runner_on_failed", "event_data": {"task": task, "ignore_errors": ignored, "res": res}}


CHECK = [{"name": "ping", "target": "001010000000001", "passed": True, "detail": ""}]


@pytest.mark.parametrize("events, status, failed_step, error_lines", [
    ([check_event(False, CHECK)], "not_working", None, []),
    ([ok_event("Copy configs"), failed_event("Restart gNB and wait for NG Setup", msg="non-zero return code",
                                             stdout_lines=["gNB did not connect to the AMF"])],
     "deploy_failed", "Restart gNB and wait for NG Setup", ["non-zero return code", "gNB did not connect to the AMF"]),
], ids=["not_working", "broken_step"])
def test_result(events, status, failed_step, error_lines):
    result = _result(events)

    assert (result.status, result.failed_step, result.error_lines) == (status, failed_step, error_lines)
    if status != "deploy_failed":
        assert result.checks == CHECK


def test_addresses_only_for_three_vms(monkeypatch):
    hosts = ONE_VM
    addresses = None
    seen = []
    monkeypatch.setattr(deploy_module, "render", lambda spec, addresses=None: seen.append(addresses) or {})
    monkeypatch.setattr(deploy_module, "vm_count", lambda spec: len(set(hosts.values())))
    monkeypatch.setattr(deploy_module.ansible_runner, "run", lambda **kw: SimpleNamespace(status="successful", rc=0, events=[]))

    deploy_module.deploy(None, hosts)

    assert seen == [addresses]


def test_hosts_must_match_the_spec(monkeypatch):
    vms = 3
    hosts = {"core": "10.0.0.5", "gnb": "10.0.0.6", "ue": "10.0.0.6"}
    monkeypatch.setattr(deploy_module, "vm_count", lambda spec: vms)
    monkeypatch.setattr(deploy_module.ansible_runner, "run", lambda **kw: pytest.fail("Ansible must not run"))

    with pytest.raises(ValueError, match=f"needs {vms} VM"):
        deploy_module.deploy(None, hosts)


def test_missing_report_from_a_vm_is_a_failed_deploy():
    result = _result([check_event(True, [])], stopped="failed, rc 2", vms=3)

    assert result.status == "deploy_failed"
    assert result.error_lines == ["snd-check ran on 1 of 3 VMs; Ansible stopped: failed, rc 2"]


def test_ansible_ending_badly_after_the_checks_is_a_failed_deploy(monkeypatch):
    monkeypatch.setattr(deploy_module, "render", lambda spec: {})
    monkeypatch.setattr(deploy_module, "vm_count", lambda spec: 1)
    monkeypatch.setattr(deploy_module.ansible_runner, "run", lambda **kw: SimpleNamespace(
        status="failed", rc=137, events=[check_event(True, CHECK)]))

    result = deploy_module.deploy(None, ONE_VM)

    assert (result.status, result.error_lines) == ("deploy_failed", ["Ansible did not end well: failed, rc 137"])


def play(name):
    return {"event": "playbook_on_play_start", "event_data": {"play": name}}


def phases_from(events, end="succeeded"):
    steps = []
    phases = _Phases(lambda *s: steps.append(s))
    for e in events:
        phases.event(e)
    phases.end(end)
    return steps


def test_broken_task_fails_its_phase_and_stops():
    events = [play("Core"), ok_event("Copy configs"), play("gNB"), failed_event("Restart gNB and wait for NG Setup"),
              play("UEs")]

    assert phases_from(events, end="failed") == [("core", "running"), ("core", "succeeded"),
                                                 ("gnb", "running"), ("gnb", "failed")]


def test_every_play_has_a_phase_and_its_vms():
    plays = yaml.safe_load((ANSIBLE_DIR / "site.yml").read_text())

    assert [p["name"] for p in plays] == list(PHASES)
    # Ansible skips a play whose group is not in the inventory, without an error
    assert [p["hosts"] for p in plays] == ["core", "gnb", "ue", "core:gnb:ue"]


def test_timeout_fails_the_open_phase_and_names_the_hung_task(monkeypatch):
    started = [{"event": "playbook_on_task_start", "event_data": {"task": t}}
               for t in ("Copy gNB config", "Restart gNB and wait for NG Setup")]

    def hang(**kw):
        kw["event_handler"](play("gNB"))
        return SimpleNamespace(status="timeout", rc=254, events=started)

    monkeypatch.setattr(deploy_module, "render", lambda spec: {})
    monkeypatch.setattr(deploy_module, "vm_count", lambda spec: 1)
    monkeypatch.setattr(deploy_module.ansible_runner, "run", hang)
    steps = []

    result = deploy_module.deploy(None, ONE_VM, on_step=lambda *s: steps.append(s))

    assert (result.status, result.failed_step, result.error_lines) == (
        "deploy_failed", "Restart gNB and wait for NG Setup", ["deploy timed out after 900 s"])
    assert steps == [("gnb", "running"), ("gnb", "failed")]


def test_ansible_crash_fails_the_open_phase(monkeypatch):
    def crash(**kw):
        kw["event_handler"](play("gNB"))
        raise RuntimeError("Ansible broke")

    monkeypatch.setattr(deploy_module, "render", lambda spec: {})
    monkeypatch.setattr(deploy_module, "vm_count", lambda spec: 1)
    monkeypatch.setattr(deploy_module.ansible_runner, "run", crash)
    steps = []

    with pytest.raises(RuntimeError, match="Ansible broke"):
        deploy_module.deploy(None, ONE_VM, on_step=lambda *s: steps.append(s))
    assert steps == [("gnb", "running"), ("gnb", "failed")]
