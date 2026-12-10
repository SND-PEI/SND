"""Job worker: runs the jobs the API saves as pending, one at a time.

    PYTHONPATH=backend python -m worker.jobs

Needs DATABASE_URL (same database as the API) and the deployment settings (.env: PROXMOX_*, SND_SSH_KEY).
"""

import os
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.models.deployment import Deployment, DeploymentCheck, Node
from app.models.job import Job, JobStep
from app.models.network_spec import NetworkSpecVersion
from shared.models.network_spec import NetworkSpec
from shared.models.statuses import JobStatus, JobStepStatus
from worker.deployment.proxmox import delete_vm
from worker.deployment.run import _vm_ids, run_deployment

ROOT = Path(__file__).resolve().parents[1]
POLL_SECONDS = 2


def now():
    return datetime.now(timezone.utc)


def take_job(db: Session) -> Job | None:
    """The oldest pending job, marked running. SKIP LOCKED: two workers never take the same job."""
    job = db.scalar(select(Job).where(Job.status == JobStatus.PENDING, Job.type.in_(("deployment", "stop")))
                    .order_by(Job.created_at).limit(1).with_for_update(skip_locked=True))
    if job is not None:
        job.status = JobStatus.RUNNING
        db.commit()
    return job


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
    deployment = db.scalar(select(Deployment).where(Deployment.job_id == job.id))
    if deployment is not None:
        deployment.status = "failed"
        deployment.error_lines = [error]
    db.commit()


def main() -> None:
    load_dotenv(ROOT / ".env", override=False)
    url = os.environ["DATABASE_URL"]
    engine = create_engine(url, pool_pre_ping=True)
    print("worker: waiting for jobs", flush=True)
    while True:
        with Session(engine, expire_on_commit=False) as db:
            job = take_job(db)
            if job is None:
                time.sleep(POLL_SECONDS)
                continue
            print(f"worker: job {job.id} ({job.type})", flush=True)
            try:
                (run_stop_job if job.type == "stop" else run_deployment_job)(db, job)
            except Exception as error:
                traceback.print_exc()
                fail(db, job, f"{type(error).__name__}: {error}")
            print(f"worker: job {job.id} -> {job.status.value}", flush=True)


if __name__ == "__main__":
    main()
