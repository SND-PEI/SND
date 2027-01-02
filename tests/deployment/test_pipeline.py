"""worker.pipeline: request -> Planner -> approval -> deploy, all external calls mocked."""
import json
import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from worker import pipeline
from worker.planner.results import PlanProposal


S1 = Path(__file__).resolve().parents[2] / "shared/examples/scenarios/s1.json"


def proposal():
    return PlanProposal.model_validate({"status": "proposal", "summary": "S1", "assumptions": ["PLMN 001/01"],
                                        "network_spec": json.loads(S1.read_text())})


@pytest.fixture
def run(monkeypatch):
    """Mocks run_deployment and delete_vm; returns them and a runner for argv/answer."""
    run_deployment = MagicMock(return_value={"status": "ok", "failed_step": None, "checks": [],
                                             "error_lines": [], "vms": [{"role": "all", "vmid": 900, "ip": "10.0.0.9"}]})
    delete_vm = MagicMock()
    monkeypatch.setattr("worker.deployment.run.run_deployment", run_deployment)
    monkeypatch.setattr("worker.deployment.proxmox.delete_vm", delete_vm)
    monkeypatch.setattr(pipeline, "load_dotenv", lambda *a, **k: None)

    def go(argv, answer="y", result=None):
        monkeypatch.setattr(sys, "argv", ["pipeline", *argv])
        monkeypatch.setattr("builtins.input", lambda _: answer)
        monkeypatch.setattr(pipeline, "plan", AsyncMock(return_value=result or proposal()))
        return pipeline.main()
    return go, run_deployment, delete_vm


def test_approved_proposal_is_deployed_and_vms_kept(run):
    go, run_deployment, delete_vm = run
    assert go(["5G network"]) == 0
    spec, deployment_id = run_deployment.call_args.args
    assert spec.name == proposal().network_spec.name
    assert deployment_id.startswith("e2e-")
    delete_vm.assert_not_called()


def test_declined_proposal_creates_nothing(run):
    go, run_deployment, _ = run
    assert go(["5G network"], answer="n") == 0
    run_deployment.assert_not_called()


def test_delete_after_removes_each_vm_with_its_deployment_id(run):
    go, run_deployment, delete_vm = run
    assert go(["5G network", "--yes", "--delete-after"]) == 0
    deployment_id = run_deployment.call_args.args[1]
    delete_vm.assert_called_once_with(900, deployment_id)
