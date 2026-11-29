"""Deploys a spec on its VM(s) with Ansible and returns what happened.

Safe to run again on the same VM: the playbook replaces configs and subscribers,
stops the old UEs and restarts the gNB.
"""

import json
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import ansible_runner

from worker.config_generator.render import render

ANSIBLE_DIR = Path(__file__).parents[2] / "infrastructure/ansible"
ROLES = ("core", "gnb", "ue")
CHECK_TASK = "Check the network"
# Same user and Python as the VM template.
HOST_VARS = "ansible_user=atnoguser\nansible_python_interpreter=/usr/bin/python3\n"
MAX_ERROR_LINES = 20
DEPLOY_TIMEOUT = 900  # seconds; S1-S4 take ~1 min
# Same values as the Backend's job step statuses.
STEP_STATUS = {
    "playbook_on_task_start": "running",
    "runner_on_ok": "succeeded",
    "runner_on_skipped": "succeeded",
    "runner_on_failed": "failed",
    "runner_on_unreachable": "failed",
}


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


def _result(events) -> DeployResult:
    """Reads the playbook events: the step that broke, or snd-check's JSON."""
    report = None
    for e in events:
        data = e.get("event_data", {})
        task = data.get("task")
        res = data.get("res", {})
        if e["event"] in ("runner_on_failed", "runner_on_unreachable") and not data.get("ignore_errors"):
            return DeployResult("deploy_failed", failed_step=task, error_lines=_error_lines(res))
        if e["event"] == "runner_on_ok" and task == CHECK_TASK:
            report = json.loads(res["stdout"])
    if report is None:
        return DeployResult("deploy_failed", error_lines=["snd-check did not run"])
    return DeployResult(
        "ok" if report["ok"] else "not_working",
        checks=report["checks"],
        error_lines=report["error_lines"],
    )


def _step(event) -> tuple[str, str] | None:
    """One playbook event -> (task name, status), or None if it is not a step change."""
    status = STEP_STATUS.get(event.get("event"))
    data = event.get("event_data", {})
    if status is None or not data.get("task"):
        return None
    # An ignored error does not stop the deploy.
    if status == "failed" and data.get("ignore_errors"):
        status = "succeeded"
    return data["task"], status


def _last_task(events) -> str | None:
    """The task that was running when the playbook stopped (e.g. the one that hung)."""
    starts = [e["event_data"].get("task") for e in events if e.get("event") == "playbook_on_task_start"]
    return starts[-1] if starts else None


def deploy(spec, hosts: dict[str, str], on_step=None, ssh_key: str | None = None) -> DeployResult:
    """hosts = VM address per role, e.g. the same IP three times on one VM.
    on_step(name, status) is called as each Ansible task starts and ends.
    ssh_key = path to SND's private key (the worker's); without it ssh uses its default key."""

    def handler(event):
        step = _step(event)
        if on_step and step:
            on_step(*step)
        return True  # keep the event for _result

    inventory = _inventory(hosts, ssh_key)
    files = render(spec)
    with tempfile.TemporaryDirectory(prefix="snd-deploy-") as tmp:
        tmp = Path(tmp)
        _write_files(files, tmp / "files")
        (tmp / "inventory.ini").write_text(inventory)
        (tmp / "runner").mkdir()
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
            return DeployResult("deploy_failed", failed_step=_last_task(run.events),
                                error_lines=[f"deploy timed out after {DEPLOY_TIMEOUT} s"])
        return _result(run.events)
