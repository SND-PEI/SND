import json
from types import SimpleNamespace

import pytest

from worker.deployment import deploy as deploy_module
from worker.deployment.deploy import CHECK_TASK, _inventory, _result, _step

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


def test_steps_from_events():
    start = {"event": "playbook_on_task_start", "event_data": {"task": "Copy configs"}}
    failed = {"event": "runner_on_failed", "event_data": {"task": "Restart gNB and wait for NG Setup"}}

    assert _step(start) == ("Copy configs", "running")
    assert _step(ok_event("Copy configs")) == ("Copy configs", "succeeded")
    assert _step(failed) == ("Restart gNB and wait for NG Setup", "failed")


def test_ignored_error_is_not_a_failed_step():
    ignored = {"event": "runner_on_failed", "event_data": {"task": "Stop old UEs", "ignore_errors": True}}

    assert _step(ignored) == ("Stop old UEs", "succeeded")


def test_other_events_are_not_steps():
    assert _step({"event": "playbook_on_stats", "event_data": {}}) is None


def test_timeout_names_the_task_that_hung(monkeypatch):
    started = [{"event": "playbook_on_task_start", "event_data": {"task": t}}
               for t in ("Copy gNB config", "Restart gNB and wait for NG Setup")]
    monkeypatch.setattr(deploy_module, "render", lambda spec: {})
    monkeypatch.setattr(deploy_module.ansible_runner, "run",
                        lambda **kw: SimpleNamespace(status="timeout", events=started))

    result = deploy_module.deploy(None, ONE_VM)

    assert (result.status, result.failed_step, result.error_lines) == (
        "deploy_failed", "Restart gNB and wait for NG Setup", ["deploy timed out after 900 s"])
