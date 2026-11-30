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


def test_inventory():
    inv = _inventory(ONE_VM, ssh_key="/secrets/snd_key")

    # one VM = the same address in every role's group
    assert all(f"[{role}]\n10.0.0.5\n" in inv for role in ("core", "gnb", "ue"))
    assert "ansible_user=atnoguser" in inv
    assert "ansible_ssh_private_key_file=/secrets/snd_key" in inv
    assert "private_key" not in _inventory(ONE_VM)
    with pytest.raises(ValueError):
        _inventory({"core": "10.0.0.5"})


def failed_event(task, ignored=False, **res):
    return {"event": "runner_on_failed", "event_data": {"task": task, "ignore_errors": ignored, "res": res}}


CHECK = [{"name": "ping", "target": "001010000000001", "passed": True, "detail": ""}]
UNREACHABLE = {"event": "runner_on_unreachable",
               "event_data": {"task": "Gathering Facts", "res": {"msg": "ssh: connect to host 10.0.0.5: No route"}}}


@pytest.mark.parametrize("events, status, failed_step, error_lines", [
    ([ok_event("Copy configs"), check_event(True, CHECK)], "ok", None, []),
    ([check_event(False, CHECK)], "not_working", None, []),
    # an ignored error (e.g. no old UEs to stop on a fresh VM) does not stop the deploy
    ([failed_event("Stop old UEs", ignored=True), check_event(True, CHECK)], "ok", None, []),
    ([ok_event("Copy configs"), failed_event("Restart gNB and wait for NG Setup", msg="non-zero return code",
                                             stdout_lines=["gNB did not connect to the AMF"])],
     "deploy_failed", "Restart gNB and wait for NG Setup", ["non-zero return code", "gNB did not connect to the AMF"]),
    ([UNREACHABLE], "deploy_failed", "Gathering Facts", ["ssh: connect to host 10.0.0.5: No route"]),
    ([ok_event("Copy configs")], "deploy_failed", None, ["snd-check did not run"]),
], ids=["ok", "not_working", "ignored_error", "broken_step", "unreachable", "no_check"])
def test_result(events, status, failed_step, error_lines):
    result = _result(events)

    assert (result.status, result.failed_step, result.error_lines) == (status, failed_step, error_lines)
    if status != "deploy_failed":
        assert result.checks == CHECK


@pytest.mark.parametrize("event, step", [
    ({"event": "playbook_on_task_start", "event_data": {"task": "Copy configs"}}, ("Copy configs", "running")),
    (ok_event("Copy configs"), ("Copy configs", "succeeded")),
    (failed_event("Restart gNB"), ("Restart gNB", "failed")),
    (failed_event("Stop old UEs", ignored=True), ("Stop old UEs", "succeeded")),
    ({"event": "playbook_on_stats", "event_data": {}}, None),
])
def test_step(event, step):
    assert _step(event) == step


def test_timeout_names_the_task_that_hung(monkeypatch):
    started = [{"event": "playbook_on_task_start", "event_data": {"task": t}}
               for t in ("Copy gNB config", "Restart gNB and wait for NG Setup")]
    monkeypatch.setattr(deploy_module, "render", lambda spec: {})
    monkeypatch.setattr(deploy_module.ansible_runner, "run",
                        lambda **kw: SimpleNamespace(status="timeout", events=started))

    result = deploy_module.deploy(None, ONE_VM)

    assert (result.status, result.failed_step, result.error_lines) == (
        "deploy_failed", "Restart gNB and wait for NG Setup", ["deploy timed out after 900 s"])
