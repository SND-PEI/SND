"""Deploys a spec on its VM(s) with Ansible and returns what happened.

Safe to run again on the same VM: the playbook replaces configs and subscribers,
stops the old UEs and restarts the gNB.
"""

import json
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import ansible_runner

from shared.models.statuses import DeploymentPhase as Phase
from worker.config_generator.render import render, vm_count

ANSIBLE_DIR = Path(__file__).parents[2] / "infrastructure/ansible"
ROLES = ("core", "gnb", "ue")
CHECK_TASK = "Check the network"
# Same user and Python as the VM template.
HOST_VARS = "ansible_user=atnoguser\nansible_python_interpreter=/usr/bin/python3\n"
MAX_ERROR_LINES = 20
DEPLOY_TIMEOUT = 900  # seconds; S1-S4 take ~1 min
# Each play of site.yml is one phase the app shows (the app picks the text).
PHASES = {"Core": Phase.CORE.value, "gNB": Phase.GNB.value, "UEs": Phase.UES.value, "Checks": Phase.CHECKS.value}
FAILED_EVENTS = ("runner_on_failed", "runner_on_unreachable")


@dataclass
class DeployResult:
    # ok | not_working (deployed, some check failed) | deploy_failed (a step broke)
    status: str
    failed_step: str | None = None
    checks: list[dict] = field(default_factory=list)
    error_lines: list[str] = field(default_factory=list)


def _inventory(hosts: dict[str, str], ssh_key: str | None = None) -> str:
    if set(hosts) != set(ROLES):
        raise ValueError(f"hosts needs exactly these keys: {', '.join(ROLES)}")
    groups = "".join(f"[{role}]\n{hosts[role]}\n\n" for role in ROLES)
    key = f"ansible_ssh_private_key_file={ssh_key}\n" if ssh_key else ""  # else ssh's default key
    return groups + "[all:vars]\n" + HOST_VARS + key


def _write_files(files: dict[str, str], root: Path) -> None:
    """Each file goes under root at its path on the VM: /etc/x -> root/etc/x."""
    for path, text in files.items():
        target = root / path.lstrip("/")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)


def _error_lines(res: dict) -> list[str]:
    lines = []
    if res.get("msg"):
        lines += str(res["msg"]).splitlines()
    lines += res.get("stdout_lines", []) + res.get("stderr_lines", [])
    return lines[-MAX_ERROR_LINES:]


def merge_reports(reports: list[dict]) -> dict:
    """snd-check reports from several VMs -> one: ok only if every VM is ok (no reports = not ok)."""
    return {
        "ok": bool(reports) and all(r["ok"] for r in reports),
        "checks": [c for r in reports for c in r["checks"]],
        "error_lines": [line for r in reports for line in r["error_lines"]],
    }


def _result(events, stopped: str = "unknown", vms: int = 1) -> DeployResult:
    """Reads the playbook events: the step that broke, or snd-check's JSON (one per VM).
    stopped = how Ansible ended (status, rc), for when neither is there."""
    reports = []  # one snd-check report per VM
    for e in events:
        data = e.get("event_data", {})
        task = data.get("task")
        res = data.get("res", {})
        if e["event"] in FAILED_EVENTS and not data.get("ignore_errors"):
            return DeployResult("deploy_failed", failed_step=task, error_lines=_error_lines(res))
        if e["event"] == "runner_on_ok" and task == CHECK_TASK:
            reports.append(json.loads(res["stdout"]))
    if not reports:
        return DeployResult("deploy_failed", error_lines=[f"Ansible stopped before snd-check ran: {stopped}"])
    if len(reports) != vms:
        return DeployResult("deploy_failed", error_lines=[
            f"snd-check ran on {len(reports)} of {vms} VMs; Ansible stopped: {stopped}"])
    report = merge_reports(reports)
    return DeployResult("ok" if report["ok"] else "not_working", checks=report["checks"],
                        error_lines=report["error_lines"])


class _Phases:
    """Groups the playbook's tasks into phases: on_step(phase, status) only when a phase
    starts (running), ends (succeeded) or breaks (failed)."""

    def __init__(self, on_step):
        self.on_step = on_step
        self.current = None
        self.failed = False

    def event(self, e):
        if self.failed:  # nothing runs after a broken step
            return
        data = e.get("event_data", {})
        if e.get("event") == "playbook_on_play_start":
            self.end("succeeded")
            self.current = PHASES.get(data.get("play"))
            if self.current:
                self.on_step(self.current, "running")
        elif e.get("event") in FAILED_EVENTS and not data.get("ignore_errors"):
            self.end("failed")

    def end(self, status):
        if self.current:
            self.on_step(self.current, status)
        self.current = None
        self.failed = status == "failed"


def _last_task(events) -> str | None:
    """The task that was running when the playbook stopped (e.g. the one that hung)."""
    starts = [e["event_data"].get("task") for e in events if e.get("event") == "playbook_on_task_start"]
    return starts[-1] if starts else None


def deploy(spec, hosts: dict[str, str], on_step=None, ssh_key: str | None = None) -> DeployResult:
    """hosts = VM address per role, e.g. the same IP three times on one VM.
    on_step(phase, status) as each phase (core, gnb, ues, checks) starts, ends or fails.
    ssh_key = path to SND's private key (the worker's); without it ssh uses its default key."""
    phases = _Phases(on_step or (lambda *_: None))

    def handler(event):
        phases.event(event)
        return True  # keep the event for _result

    inventory = _inventory(hosts, ssh_key)
    # Before anything is copied: the VMs must be the ones the spec asks for.
    vms, ips = vm_count(spec), len(set(hosts.values()))
    if ips != vms:
        raise ValueError(f"The spec needs {vms} VM(s) but hosts has {ips} different IP(s)")
    # One VM keeps the loopback addresses; on 3 VMs the files need each VM's IP.
    files = render(spec) if len(set(hosts.values())) == 1 else render(spec, hosts)
    with tempfile.TemporaryDirectory(prefix="snd-deploy-") as tmp:
        tmp = Path(tmp)
        _write_files(files, tmp / "files")
        (tmp / "inventory.ini").write_text(inventory)
        (tmp / "runner").mkdir()
        try:
            run = ansible_runner.run(
                private_data_dir=str(tmp / "runner"),
                project_dir=str(ANSIBLE_DIR),
                playbook="site.yml",
                inventory=str(tmp / "inventory.ini"),
                extravars={"files_dir": str(tmp / "files")},
                quiet=True,
                event_handler=handler,
                timeout=DEPLOY_TIMEOUT,
            )
            if run.status == "timeout":
                result = DeployResult("deploy_failed", failed_step=_last_task(run.events),
                                      error_lines=[f"deploy timed out after {DEPLOY_TIMEOUT} s"])
            else:
                stopped = f"{run.status}, rc {run.rc}"
                result = _result(run.events, stopped=stopped, vms=vms)
                # Every report is there but Ansible still ended badly (e.g. it was killed).
                if result.status != "deploy_failed" and (run.status != "successful" or run.rc != 0):
                    result = DeployResult("deploy_failed", checks=result.checks,
                                          error_lines=[f"Ansible did not end well: {stopped}"])
        except Exception:  # Ansible itself broke: don't leave the phase showing as running
            phases.end("failed")
            raise
        # Closes the last phase; also when the run stopped early (timeout).
        phases.end("failed" if result.status == "deploy_failed" else "succeeded")
        return result
