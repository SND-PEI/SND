"""The job worker against a disposable PostgreSQL database; Planner, run_deployment and delete_vm are fakes."""
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from backend.tests.database_safety import reset_test_database
from app.models.conversation import Conversation, Message
from app.models.deployment import Deployment, DeploymentCheck, Node
from app.models.job import Job, JobStep
from app.models.network_spec import NetworkSpecModel, NetworkSpecVersion
from app.models.user import User
from shared.models.network_spec import NetworkSpec
from shared.models.statuses import JobStatus
from worker import jobs

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL is not set")
S1 = json.loads((Path(__file__).parents[2] / "shared/examples/scenarios/s1.json").read_text())


@pytest.fixture
def db():
    reset_test_database(URL)
    engine = create_engine(URL)
    with Session(engine, expire_on_commit=False) as session:
        yield session
        # These tests commit jobs; do not leak a pending job into other suites.
        session.rollback()
        reset_test_database(URL)
    engine.dispose()


def user_and_conversation(db):
    user = User(email="worker@example.com", password_hash="x")
    db.add(user)
    db.flush()
    conversation = Conversation(user_id=user.id, title="t")
    db.add(conversation)
    db.flush()
    return user, conversation


def planning_job(db, user, conversation, text):
    message = Message(conversation_id=conversation.id, sender="user", text=text)
    db.add(message)
    db.flush()
    job = Job(user_id=user.id, conversation_id=conversation.id, triggering_message_id=message.id,
              type="planning", status=JobStatus.RUNNING)
    db.add(job)
    db.commit()
    return job


def deployment_job(db, job_type="deployment", status="pending"):
    user, conversation = user_and_conversation(db)
    spec = NetworkSpecModel(user_id=user.id, conversation_id=conversation.id)
    db.add(spec)
    db.flush()
    db.add(NetworkSpecVersion(spec_id=spec.id, version=1, status="approved", spec_data={**S1, "revision": 1}))
    job = Job(user_id=user.id, type=job_type, status=JobStatus.RUNNING)
    db.add(job)
    db.flush()
    deployment = Deployment(user_id=user.id, spec_id=spec.id, version=1, job_id=job.id, status=status)
    db.add(deployment)
    db.commit()
    return job, deployment


def test_planning_proposals_become_versions_and_questions_stay_text(db, monkeypatch):
    user, conversation = user_and_conversation(db)
    results = iter([
        SimpleNamespace(status="proposal", network_spec=NetworkSpec.model_validate(S1),
                        summary="One gNB, one UE.", assumptions=["SST 1"]),
        SimpleNamespace(status="proposal", network_spec=NetworkSpec.model_validate(S1),
                        summary="Now two UEs.", assumptions=[]),
        SimpleNamespace(status="clarification", questions=["How many UEs?"]),
    ])

    async def fake_plan(text, history):
        return next(results)
    monkeypatch.setattr(jobs, "plan", fake_plan)

    for text in ("Build S1", "Actually two", "Change it"):
        job = planning_job(db, user, conversation, text)
        jobs.run_planning_job(db, job)
        assert job.status == JobStatus.SUCCEEDED

    answers = db.scalars(select(Message).where(Message.sender == "assistant").order_by(Message.sent_at)).all()
    assert [(a.text, a.spec_version) for a in answers] == [
        ("One gNB, one UE.\n- SST 1", 1), ("Now two UEs.", 2), ("How many UEs?", None)]
    versions = db.scalars(select(NetworkSpecVersion).order_by(NetworkSpecVersion.version)).all()
    assert [(v.version, v.spec_data["revision"]) for v in versions] == [(1, 1), (2, 2)]


@pytest.mark.parametrize("result, deployment_status, job_status", [
    ({"status": "ok", "failed_step": None, "error_lines": []}, "running", JobStatus.SUCCEEDED),
    ({"status": "deploy_failed", "failed_step": "Start gNB", "error_lines": ["gNB died"]}, "failed", JobStatus.FAILED),
])
def test_deployment_saves_steps_vms_checks_and_status(db, monkeypatch, result, deployment_status, job_status):
    job, deployment = deployment_job(db)

    def fake_run(spec, vm_id, on_step=None, vms=None):
        assert vm_id == deployment.id.hex[:8]
        on_step("vms", "running")
        on_step("vms", "succeeded")
        on_step("gnb", "running")
        on_step("gnb", "failed" if result["failed_step"] else "succeeded")
        return {**result, "vms": [{"role": "all", "vmid": 140, "ip": "10.0.0.5"}],
                "checks": [{"name": "nf_running", "target": "amf", "passed": True, "detail": "active"}]}
    monkeypatch.setattr(jobs, "run_deployment", fake_run)

    jobs.run_deployment_job(db, job)

    assert (deployment.status, job.status) == (deployment_status, job_status)
    assert deployment.error_lines == result["error_lines"]
    steps = db.scalars(select(JobStep).where(JobStep.job_id == job.id).order_by(JobStep.position)).all()
    assert [(s.name, s.status.value, s.error) for s in steps] == [
        ("vms", "succeeded", None), ("gnb", "failed", "Start gNB") if result["failed_step"] else ("gnb", "succeeded", None)]
    # A failed network keeps its VM, saved so stop can delete it.
    node = db.scalar(select(Node).where(Node.deployment_id == deployment.id))
    assert (node.name, node.vmid, node.address) == (f"snd-{deployment.id.hex[:8]}", 140, "10.0.0.5")
    check = db.scalar(select(DeploymentCheck).where(DeploymentCheck.deployment_id == deployment.id))
    assert (check.name, check.target, check.passed) == ("nf_running", "amf", True)


def test_stop_keeps_a_vm_it_could_not_delete_so_stop_can_be_retried(db, monkeypatch):
    job, deployment = deployment_job(db, job_type="stop", status="stopping")
    for vmid in (141, 142):
        db.add(Node(deployment_id=deployment.id, name=f"snd-x{vmid}", type="all", vmid=vmid, state="running",
                    created_by="snd"))
    db.commit()
    deleted, tries = [], []

    def fake_delete(vmid, name):
        tries.append(vmid)
        if tries.count(142) == 1 and vmid == 142:  # 142 fails on the first stop only
            raise RuntimeError("Proxmox busy")
        deleted.append((vmid, name))
    monkeypatch.setattr(jobs, "delete_vm", fake_delete)

    jobs.run_stop_job(db, job)
    assert (deployment.status, job.status) == ("failed", JobStatus.FAILED)
    assert deployment.error_lines == ["could not delete VM 142: Proxmox busy"]

    retry = Job(user_id=job.user_id, type="stop", status=JobStatus.RUNNING)
    db.add(retry)
    db.flush()
    deployment.job_id = retry.id
    db.commit()
    jobs.run_stop_job(db, retry)
    assert (deployment.status, retry.status) == ("stopped", JobStatus.SUCCEEDED)
    assert deleted == [(141, "x141"), (142, "x142")]  # 141 is not deleted twice


def test_recover_fails_jobs_a_dead_worker_left_running(db):
    job, deployment = deployment_job(db, status="deploying")  # job is running
    waiting = Job(user_id=job.user_id, type="deployment", status=JobStatus.PENDING)
    db.add(waiting)
    db.commit()

    jobs.recover(db)

    db.refresh(job), db.refresh(deployment), db.refresh(waiting)
    assert (job.status, deployment.status) == (JobStatus.FAILED, "failed")  # now stop accepts it
    assert deployment.error_lines == ["the worker stopped during this job"]
    assert waiting.status == JobStatus.PENDING


def test_startup_recovery_fails_recent_and_old_diagnoses_without_losing_evidence(db):
    from datetime import datetime, timedelta, timezone
    from app.models.diagnosis import Diagnosis

    deploy_job, deployment = deployment_job(db, status="running")
    deploy_job.status = JobStatus.SUCCEEDED
    recent = datetime.now(timezone.utc)
    partial_result = {"evidence": [{"id": "e1", "tool": "get_checks",
                                    "output": {"observed": "before interruption"}}]}
    diagnoses = []
    for status, updated_at in ((JobStatus.RUNNING, recent),
                               (JobStatus.RUNNING, recent - timedelta(hours=1)),
                               (JobStatus.PENDING, recent), (JobStatus.SUCCEEDED, recent)):
        job = Job(user_id=deploy_job.user_id, type="diagnosis", status=status, updated_at=updated_at)
        db.add(job)
        db.flush()
        row = Diagnosis(job_id=job.id, deployment_id=deployment.id, result=partial_result)
        db.add(row)
        diagnoses.append((job, row, status))
    # Recovery handles both an existing running step and a crash before step creation.
    db.add(JobStep(job_id=diagnoses[0][0].id, position=0, name="diagnosis", status="running"))
    db.commit()

    jobs.recover(db)
    jobs.recover(db)  # A repeated startup must preserve terminal state and evidence.

    for job, row, original_status in diagnoses:
        db.refresh(job), db.refresh(row)
        assert row.result == partial_result
        step = db.scalar(select(JobStep).where(JobStep.job_id == job.id, JobStep.position == 0))
        if original_status == JobStatus.RUNNING:
            assert job.status == JobStatus.FAILED
            assert (step.status.value, step.error) == ("failed", "execution_failed")
        else:
            assert job.status == original_status
            assert step is None
    db.refresh(deployment)
    assert deployment.status == "running"
