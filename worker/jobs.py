"""Job worker: runs the jobs the API saves as pending, one at a time (planning, deployment, stop, diagnosis).

    PYTHONPATH=backend python -m worker.jobs

Run exactly one worker: at start it fails the jobs a dead worker left running.

Needs DATABASE_URL (same database as the API), the deployment settings (.env: PROXMOX_*, SND_SSH_KEY),
SKYNET_API_KEY and IT_EMBEDDING_MODEL for the Planner and its RAG tool.
"""

import asyncio
import json
import os
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.models.conversation import Conversation, Message
from app.models.deployment import Deployment, DeploymentCheck, Node
from app.models.job import Job, JobStep
from app.models.network_spec import NetworkSpecModel, NetworkSpecVersion
from shared.models.network_spec import NetworkSpec
from shared.models.planner_history import HistoryMessage
from shared.models.statuses import JobStatus, JobStepStatus
from worker.deployment.proxmox import delete_vm
from worker.deployment.run import _vm_ids, run_deployment

ROOT = Path(__file__).resolve().parents[1]
POLL_SECONDS = 2
HISTORY_LIMIT = 40  # same limit as the Planner's own conversation history
JOB_TYPES = ("planning", "deployment", "stop", "diagnosis")


def now():
    return datetime.now(timezone.utc)


def take_job(db: Session) -> Job | None:
    """The oldest pending job, marked running. SKIP LOCKED: two workers never take the same job."""
    job = db.scalar(select(Job).where(Job.status == JobStatus.PENDING, Job.type.in_(JOB_TYPES))
                    .order_by(Job.created_at).limit(1).with_for_update(skip_locked=True))
    if job is not None:
        job.status = JobStatus.RUNNING
        db.commit()
    return job


def planner_history(db: Session, job: Job, request: Message) -> list[HistoryMessage]:
    """The conversation before this message. A proposal carries its spec, so the Planner can change it."""
    rows = list(db.scalars(select(Message).where(
        Message.conversation_id == job.conversation_id, Message.sender.in_(("user", "assistant")),
        Message.sent_at < request.sent_at).order_by(Message.sent_at.desc()).limit(HISTORY_LIMIT)))[::-1]
    while rows and rows[0].sender != "user":  # don't start with an answer whose question was cut off
        rows.pop(0)
    history = []
    for row in rows:
        text = row.text
        if row.spec_id is not None:
            version = db.get(NetworkSpecVersion, (row.spec_id, row.spec_version))
            text += f"\n\nNetworkSpec version {row.spec_version}:\n" + json.dumps(version.spec_data)
        history.append(HistoryMessage(role=row.sender, content=text))
    return history


async def plan(text: str, history: list[HistoryMessage]):
    """The Planner with its read-only tools: Proxmox resources and RAG."""
    from worker.planner.__main__ import demo_registry
    from worker.planner.agent import PlannerAgent
    from worker.planner.client import SkynetClient, SkynetSettings

    registry = await demo_registry(with_rag=True)
    agent = PlannerAgent(SkynetClient(SkynetSettings.from_env()), registry)
    return await agent.plan(text, history=history)


def run_planning_job(db: Session, job: Job) -> None:
    request = db.get(Message, job.triggering_message_id)
    result = asyncio.run(plan(request.text, planner_history(db, job, request)))
    answer = Message(conversation_id=job.conversation_id, sender="assistant")
    if result.status == "proposal":
        # One spec per conversation; every proposal is its next version.
        model = db.scalar(select(NetworkSpecModel).where(NetworkSpecModel.conversation_id == job.conversation_id))
        if model is None:
            model = NetworkSpecModel(user_id=job.user_id, conversation_id=job.conversation_id)
            db.add(model)
            db.flush()
        latest = db.scalar(select(NetworkSpecVersion.version).where(NetworkSpecVersion.spec_id == model.id)
                           .order_by(NetworkSpecVersion.version.desc()).limit(1)) or 0
        spec = result.network_spec.model_copy(update={"revision": latest + 1})
        db.add(NetworkSpecVersion(spec_id=model.id, version=latest + 1, status="validated",
                                  spec_data=spec.model_dump(mode="json"), produced_by_job_id=job.id))
        db.flush()
        answer.text = "\n".join([result.summary, *(f"- {a}" for a in result.assumptions)])
        answer.spec_id, answer.spec_version = model.id, latest + 1
        # The first proposal names the conversation after its network: "office-5g" -> "Office 5g".
        conversation = db.get(Conversation, job.conversation_id)
        if conversation.title == "New conversation":
            words = spec.name.replace("-", " ").strip()
            conversation.title = words[:1].upper() + words[1:]
    elif result.status == "clarification":
        answer.text = "\n".join(result.questions)
    else:
        answer.text = result.reason
    db.add(answer)
    job.status = JobStatus.SUCCEEDED
    db.commit()


def run_deployment_job(db: Session, job: Job) -> None:
    deployment = db.scalar(select(Deployment).where(Deployment.job_id == job.id))
    row = db.scalar(select(NetworkSpecVersion).where(NetworkSpecVersion.spec_id == deployment.spec_id,
                                                     NetworkSpecVersion.version == deployment.version))
    spec = NetworkSpec.model_validate(row.spec_data)
    vm_id = deployment.id.hex[:8]  # short VM names: snd-<8 chars>[-role]
    deployment.status = "deploying"
    deployment.started_at = now()
    db.commit()

    steps: dict[str, JobStep] = {}

    def on_step(phase: str, status: str) -> None:
        # One job step per phase, in the order the phases start.
        if phase not in steps:
            steps[phase] = JobStep(job_id=job.id, position=len(steps), name=phase)
            db.add(steps[phase])
        steps[phase].status = JobStepStatus(status)
        db.commit()

    result = run_deployment(spec, vm_id, on_step=on_step)

    if result["failed_step"]:
        failed = next((s for s in steps.values() if s.status == JobStepStatus.FAILED), None)
        if failed is not None:
            failed.error = result["failed_step"]
            failed.error_lines = result["error_lines"]
    names = _vm_ids(spec, vm_id)
    for vm in result["vms"]:
        db.add(Node(deployment_id=deployment.id, name=f"snd-{names[vm['role']]}", type=vm["role"],
                    address=vm["ip"], vmid=vm["vmid"], state="running", created_by="snd"))
    for check in result["checks"]:
        db.add(DeploymentCheck(deployment_id=deployment.id, name=check["name"], target=check.get("target"),
                               passed=check["passed"], detail=check.get("detail") or ""))
    deployment.error_lines = result["error_lines"]
    ok = result["status"] == "ok"
    deployment.status = "running" if ok else "failed"
    job.status = JobStatus.SUCCEEDED if ok else JobStatus.FAILED
    db.commit()


def run_stop_job(db: Session, job: Job) -> None:
    """Delete every VM of the deployment. A VM that can't be deleted stays saved, so stop can be retried."""
    deployment = db.scalar(select(Deployment).where(Deployment.job_id == job.id))
    step = JobStep(job_id=job.id, position=0, name="stop", status=JobStepStatus.RUNNING)
    db.add(step)
    db.commit()
    errors = []
    for node in db.scalars(select(Node).where(Node.deployment_id == deployment.id, Node.state != "deleted")):
        try:
            delete_vm(node.vmid, node.name.removeprefix("snd-"))
            node.state = "deleted"
        except Exception as error:
            errors.append(f"could not delete VM {node.vmid}: {error}")
        db.commit()
    if errors:
        step.status, step.error, step.error_lines = JobStepStatus.FAILED, "delete VMs", errors
        deployment.status, deployment.error_lines = "failed", errors
        job.status = JobStatus.FAILED
    else:
        step.status = JobStepStatus.SUCCEEDED
        deployment.status, deployment.stopped_at = "stopped", now()
        job.status = JobStatus.SUCCEEDED
    db.commit()


def fail(db: Session, job: Job, error: str) -> None:
    """An unexpected error (a bug, a spec render() refuses): the job and its deployment end as failed."""
    db.rollback()
    job = db.get(Job, job.id)
    job.status = JobStatus.FAILED
    if job.type == "planning":  # the user sees an answer, not a request that never ends; details are in the log
        db.add(Message(conversation_id=job.conversation_id, sender="assistant",
                       text="I could not plan this request because of an internal error. Please try again."))
    if job.type == "diagnosis":
        step = db.scalar(select(JobStep).where(JobStep.job_id == job.id, JobStep.position == 0))
        if step is None:
            step = JobStep(job_id=job.id, position=0, name="diagnosis")
            db.add(step)
        step.status, step.error = JobStepStatus.FAILED, "execution_failed"
    deployment = db.scalar(select(Deployment).where(Deployment.job_id == job.id))
    if deployment is not None:
        deployment.status = "failed"
        deployment.error_lines = [error]
    db.commit()


def run_diagnosis_job(db: Session, job: Job) -> None:
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from app.diagnosis_worker import run_next

    async def execute():
        engine = create_async_engine(db.bind.url)
        try:
            factory = async_sessionmaker(engine, expire_on_commit=False)
            await run_next(factory, job.id)
        finally:
            await engine.dispose()
    asyncio.run(execute())
    db.expire_all()


def recover(db: Session) -> None:
    """At start: a job still running was left by a worker that died, so it fails and its deployment can be
    stopped. Assumes one worker. VMs a dead deployment job made are not saved yet and stay on Proxmox."""
    for job in db.scalars(select(Job).where(Job.status == JobStatus.RUNNING, Job.type.in_(JOB_TYPES))).all():
        print(f"worker: job {job.id} ({job.type}) was left running -> failed", flush=True)
        fail(db, job, "the worker stopped during this job")


def main() -> None:
    load_dotenv(ROOT / ".env", override=False)
    url = os.environ["DATABASE_URL"]
    engine = create_engine(url, pool_pre_ping=True)
    with Session(engine, expire_on_commit=False) as db:
        recover(db)
    print("worker: waiting for jobs", flush=True)
    while True:
        with Session(engine, expire_on_commit=False) as db:
            job = take_job(db)
            if job is None:
                time.sleep(POLL_SECONDS)
                continue
            print(f"worker: job {job.id} ({job.type})", flush=True)
            try:
                if job.type == "planning":
                    run_planning_job(db, job)
                elif job.type == "stop":
                    run_stop_job(db, job)
                elif job.type == "diagnosis":
                    run_diagnosis_job(db, job)
                else:
                    run_deployment_job(db, job)
            except Exception as error:
                traceback.print_exc()
                fail(db, job, f"{type(error).__name__}: {error}")
            print(f"worker: job {job.id} -> {job.status.value}", flush=True)


if __name__ == "__main__":
    main()
