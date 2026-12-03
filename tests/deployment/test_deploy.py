import json
from types import SimpleNamespace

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
], ids=["ok", "not_working", "ignored_error", "broken_step", "unreachable"])
def test_result(events, status, failed_step, error_lines):
    result = _result(events)

    assert (result.status, result.failed_step, result.error_lines) == (status, failed_step, error_lines)
    if status != "deploy_failed":
        assert result.checks == CHECK


@pytest.mark.parametrize("hosts, addresses", [
    (ONE_VM, None),
    ({"core": "10.0.0.5", "gnb": "10.0.0.6", "ue": "10.0.0.7"}, {"core": "10.0.0.5", "gnb": "10.0.0.6", "ue": "10.0.0.7"}),
], ids=["one_vm", "three_vms"])
def test_addresses_only_for_three_vms(monkeypatch, hosts, addresses):
    seen = []
    monkeypatch.setattr(deploy_module, "render", lambda spec, addresses=None: seen.append(addresses) or {})
    monkeypatch.setattr(deploy_module, "vm_count", lambda spec: len(set(hosts.values())))
    monkeypatch.setattr(deploy_module.ansible_runner, "run", lambda **kw: SimpleNamespace(status="successful", rc=0, events=[]))

    deploy_module.deploy(None, hosts)

    assert seen == [addresses]


@pytest.mark.parametrize("vms, hosts", [
    (3, ONE_VM),
    (1, {"core": "10.0.0.5", "gnb": "10.0.0.6", "ue": "10.0.0.7"}),
    (3, {"core": "10.0.0.5", "gnb": "10.0.0.6", "ue": "10.0.0.6"}),
], ids=["spec_3_hosts_1", "spec_1_hosts_3", "spec_3_hosts_2"])
def test_hosts_must_match_the_spec(monkeypatch, vms, hosts):
    monkeypatch.setattr(deploy_module, "vm_count", lambda spec: vms)
    monkeypatch.setattr(deploy_module.ansible_runner, "run", lambda **kw: pytest.fail("Ansible must not run"))

    with pytest.raises(ValueError, match=f"needs {vms} VM"):
        deploy_module.deploy(None, hosts)


def test_reports_from_every_vm_are_merged():
    core = [{"name": "nf_running", "target": "amf", "passed": True, "detail": ""}]
    ue = [{"name": "ping", "target": "001010000000001/internet", "passed": False, "detail": "8.8.8.8 unreachable"}]

    result = _result([check_event(True, core), check_event(False, ue)], vms=2)

    assert (result.status, result.checks) == ("not_working", core + ue)


def test_missing_report_from_a_vm_is_a_failed_deploy():
    result = _result([check_event(True, [])], stopped="failed, rc 2", vms=3)

    assert result.status == "deploy_failed"
    assert result.error_lines == ["snd-check ran on 1 of 3 VMs; Ansible stopped: failed, rc 2"]


def test_ansible_stopped_without_check_says_how():
    result = _result([ok_event("Copy configs")], stopped="canceled, rc 137")

    assert result.status == "deploy_failed"
    assert result.error_lines == ["Ansible stopped before snd-check ran: canceled, rc 137"]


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


def test_tasks_grouped_into_phases():
    events = [play("Core"), ok_event("Copy configs"), failed_event("Stop old UEs", ignored=True), ok_event("Restart NFs"),
              play("gNB"), ok_event("Copy gNB config")]

    assert phases_from(events) == [("core", "running"), ("core", "succeeded"),
                                   ("gnb", "running"), ("gnb", "succeeded")]


def test_broken_task_fails_its_phase_and_stops():
    events = [play("Core"), ok_event("Copy configs"), play("gNB"), failed_event("Restart gNB and wait for NG Setup"),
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
    monkeypatch.setattr(deploy_module, "vm_count", lambda spec: 1)
    monkeypatch.setattr(deploy_module.ansible_runner, "run", crash)
    steps = []

    with pytest.raises(RuntimeError):
        deploy_module.deploy(None, ONE_VM, on_step=lambda *s: steps.append(s))
    assert steps == [("core", "running"), ("core", "failed")]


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
