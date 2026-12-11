"""Diagnosis handler for the shared jobs worker; network I/O uses short transactions."""
import asyncio
import os
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from app.models.diagnosis import Diagnosis
from app.models.job import Job, JobStep
from app.models.deployment import Deployment, Node
from app.models.network_spec import NetworkSpecVersion
from app.repositories.diagnosis_repository import SQLAlchemyDiagnosisRepository
from shared.models.diagnosis import DiagnosisRequest
from worker.diagnosis.agent import DiagnosisAgent
from worker.planner.client import SkynetClient, SkynetSettings


class DiagnosisCancelled(Exception):
    """One job was cancelled; the worker itself must continue."""


def model_settings():
    settings = SkynetSettings.from_env()
    model = os.getenv('DIAGNOSIS_MODEL', '').strip()
    return SkynetSettings.model_validate(settings.model_dump() | {'model': model}) if model else settings


async def inventory(db, deployment_id):
    nodes = await db.scalars(select(Node).where(Node.deployment_id == deployment_id,
        Node.state != 'deleted').order_by(Node.type, Node.id))
    return [dict(role=node.type, vmid=node.vmid, ip=node.address) for node in nodes]


async def build_request(db, job, deployment):
    vms = await inventory(db, deployment.id)
    expected = job.input
    if (str(deployment.spec_id), deployment.version, vms) != (
            expected.get('spec_id'), expected.get('spec_version'), expected.get('vms')):
        raise ValueError('Deployment context changed after enqueue')
    version = await db.get(NetworkSpecVersion, (deployment.spec_id, deployment.version))
    return DiagnosisRequest(deployment_id=deployment.id, job_id=job.id, spec_id=deployment.spec_id,
        spec_version=deployment.version, spec=version.spec_data,
        purpose='health_check' if deployment.status == 'running' else 'investigate',
        failure=dict(status='ok' if deployment.status == 'running' else 'not_working',
                     vms=vms, error_lines=deployment.error_lines))


async def finish(factory, ident, status, error=None):
    async with factory.begin() as db:
        job = await db.scalar(select(Job).where(Job.id == ident).with_for_update()
                              .execution_options(populate_existing=True))
        if job is None or job.status != 'running':
            return
        job.status = status
        step = await db.scalar(select(JobStep).where(JobStep.job_id == ident, JobStep.position == 0))
        if step is None:
            step = JobStep(job_id=ident, position=0, name='diagnosis')
            db.add(step)
        step.status, step.error = status, error


async def recover(factory):
    async with factory.begin() as db:
        jobs = list(await db.scalars(select(Job).where(Job.type == 'diagnosis', Job.status == 'running',
            Job.updated_at < datetime.now(timezone.utc) - timedelta(seconds=660))
            .with_for_update(skip_locked=True)))
        for job in jobs:
            job.status = 'failed'
            step = await db.scalar(select(JobStep).where(JobStep.job_id == job.id, JobStep.position == 0))
            if step is None:
                step = JobStep(job_id=job.id, position=0, name='diagnosis')
                db.add(step)
            step.status, step.error = 'failed', 'timeout'
        return len(jobs)


async def run_next(factory, job_id=None):
    async with factory.begin() as db:
        query = select(Job).where(Job.type == 'diagnosis')
        query = query.where(Job.id == job_id, Job.status == 'running') if job_id else query.where(Job.status == 'pending')
        job = await db.scalar(query.order_by(Job.created_at).with_for_update(skip_locked=True).limit(1))
        if job is None:
            return False
        ident, owner = job.id, job.user_id
        row = await db.scalar(select(Diagnosis).where(Diagnosis.job_id == ident))
        job.status = 'running'
        allow_rag = job.input.get('with_rag', False)
        diagnosis_id = row.id if row else None
        step = await db.scalar(select(JobStep).where(JobStep.job_id == ident, JobStep.position == 0))
        if step is None:
            step = JobStep(job_id=ident, position=0, name='diagnosis')
            db.add(step)
        step.status = 'running'
        try:
            dep = await db.get(Deployment, row.deployment_id) if row else None
            if dep is None or dep.user_id != owner or dep.status not in ('running', 'failed'):
                raise ValueError('Deployment unavailable')
            request = await build_request(db, job, dep)
        except (ValueError, AttributeError):
            request = None
    if request is None:
        await finish(factory, ident, 'failed', 'execution_failed')
        return True

    async def progress(evidence):
        async with factory.begin() as db:
            job = await db.get(Job, ident, populate_existing=True)
            if job is None or job.status != 'running':
                raise DiagnosisCancelled()
            await SQLAlchemyDiagnosisRepository(db).record_evidence(owner, diagnosis_id, evidence)

    task = None
    try:
        task = asyncio.create_task(DiagnosisAgent(SkynetClient(model_settings()),
            allow_active_probes=True, on_evidence=progress, allow_rag=allow_rag).run(request))
        while not task.done():
            await asyncio.wait({task}, timeout=.5)
            async with factory.begin() as db:
                job = await db.get(Job, ident, populate_existing=True)
                if job is None or job.status != 'running':
                    raise DiagnosisCancelled()
        result = await task
        async with factory.begin() as db:
            job = await db.scalar(select(Job).where(Job.id == ident).with_for_update()
                                  .execution_options(populate_existing=True))
            if job.status == 'running':
                await SQLAlchemyDiagnosisRepository(db).complete(owner, diagnosis_id, result)
                job.status = 'succeeded'
                step = await db.scalar(select(JobStep).where(JobStep.job_id == ident, JobStep.position == 0))
                step.status = 'succeeded'
    except (DiagnosisCancelled, asyncio.CancelledError) as error:
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        await finish(factory, ident, 'failed', 'cancelled')
        if isinstance(error, asyncio.CancelledError):
            raise
    except Exception:
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        await finish(factory, ident, 'failed', 'execution_failed')
    return True
