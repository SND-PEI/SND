import json

import pytest

import yaml

from worker.deployment import deploy as deploy_module
from worker.deployment.deploy import ANSIBLE_DIR, CHECK_TASK, PHASES, _inventory, _Phases, _result

ONE_VM = {"core": "10.0.0.5", "gnb": "10.0.0.5", "ue": "10.0.0.5"}


def ok_event(task, res=None):
    return {"event": "runner_on_ok", "event_data": {"task": task, "res": res or {}}}


def check_event(ok, checks):
    report = {"ok": ok, "checks": checks, "error_lines": []}
    return ok_event(CHECK_TASK, {"stdout": json.dumps(report)})


def test_inventory_one_vm_in_every_group():
    inv = _inventory(ONE_VM)

    assert "[core]\n10.0.0.5\n" in inv
    assert "[gnb]\n10.0.0.5\n" in inv
    assert "[ue]\n10.0.0.5\n" in inv
    assert "ansible_user=atnoguser" in inv


def test_inventory_with_snd_key():
    inv = _inventory(ONE_VM, ssh_key="/secrets/snd_key")

    assert "ansible_ssh_private_key_file=/secrets/snd_key" in inv
    assert "private_key" not in _inventory(ONE_VM)


def test_inventory_needs_every_role():
    with pytest.raises(ValueError):
        _inventory({"core": "10.0.0.5"})


def test_all_checks_pass():
    checks = [{"name": "ping", "target": "001010000000001", "passed": True, "detail": ""}]

    result = _result([ok_event("Copy configs"), check_event(True, checks)])

    assert result.status == "ok"
    assert result.checks == checks


def test_failed_check_is_not_working():
    checks = [{"name": "ping", "target": "001010000000001", "passed": False, "detail": "no reply"}]

    result = _result([check_event(False, checks)])

    assert result.status == "not_working"
    assert result.failed_step is None


def test_broken_step_is_deploy_failed():
    failed = {
        "event": "runner_on_failed",
        "event_data": {
            "task": "Restart gNB and wait for NG Setup",
            "res": {"msg": "non-zero return code", "stdout_lines": ["gNB did not connect to the AMF"]},
        },
    }

    result = _result([ok_event("Copy configs"), failed])

    assert result.status == "deploy_failed"
    assert result.failed_step == "Restart gNB and wait for NG Setup"
    assert "gNB did not connect to the AMF" in result.error_lines


def test_unreachable_vm_is_deploy_failed():
    unreachable = {
        "event": "runner_on_unreachable",
        "event_data": {"task": "Gathering Facts", "res": {"msg": "ssh: connect to host 10.0.0.5 port 22: No route"}},
    }

    result = _result([unreachable])

    assert result.status == "deploy_failed"
    assert result.failed_step == "Gathering Facts"


def test_ansible_stopped_without_check_says_how():
    result = _result([ok_event("Copy configs")], stopped="canceled, rc 137")

    assert result.status == "deploy_failed"
    assert result.error_lines == ["Ansible stopped before snd-check ran: canceled, rc 137"]


def play(name):
    return {"event": "playbook_on_play_start", "event_data": {"play": name}}


def failed(task, ignored=False):
    return {"event": "runner_on_failed", "event_data": {"task": task, "ignore_errors": ignored}}


def phases_from(events, end="succeeded"):
    steps = []
    phases = _Phases(lambda *s: steps.append(s))
    for e in events:
        phases.event(e)
    phases.end(end)
    return steps


def test_tasks_grouped_into_phases():
    events = [play("Core"), ok_event("Copy configs"), failed("Stop old UEs", ignored=True), ok_event("Restart NFs"),
              play("gNB"), ok_event("Copy gNB config")]

    assert phases_from(events) == [("core", "running"), ("core", "succeeded"),
                                   ("gnb", "running"), ("gnb", "succeeded")]


def test_broken_task_fails_its_phase_and_stops():
    events = [play("Core"), ok_event("Copy configs"), play("gNB"), failed("Restart gNB and wait for NG Setup"),
              play("UEs")]

    assert phases_from(events, end="failed") == [("core", "running"), ("core", "succeeded"),
                                                 ("gnb", "running"), ("gnb", "failed")]


def test_every_play_has_a_phase():
    plays = yaml.safe_load((ANSIBLE_DIR / "site.yml").read_text())

    assert [p["name"] for p in plays] == list(PHASES)


def test_ansible_crash_fails_the_open_phase(monkeypatch):
    def crash(**kw):
        kw["event_handler"](play("Core"))
        raise RuntimeError("ansible-playbook not found")

    monkeypatch.setattr(deploy_module, "render", lambda spec: {})
    monkeypatch.setattr(deploy_module.ansible_runner, "run", crash)
    steps = []

    with pytest.raises(RuntimeError):
        deploy_module.deploy(None, ONE_VM, on_step=lambda *s: steps.append(s))
    assert steps == [("core", "running"), ("core", "failed")]
