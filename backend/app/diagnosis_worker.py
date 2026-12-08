"""Persisted Diagnosis queue; short transactions around real async agent execution."""
import asyncio
import os
from datetime import datetime, timedelta, timezone
from sqlalchemy import select
from app.models.diagnosis import Diagnosis
from app.models.job import Job
from app.models.deployment import Deployment
from app.repositories.diagnosis_repository import SQLAlchemyDiagnosisRepository
from shared.models.diagnosis import DiagnosisRequest
from worker.diagnosis.agent import DiagnosisAgent
from worker.planner.client import SkynetClient, SkynetSettings


def model_settings():
    settings=SkynetSettings.from_env()
    model=os.getenv('DIAGNOSIS_MODEL','').strip()
    return SkynetSettings.model_validate(settings.model_dump() | {'model':model}) if model else settings


async def recover(factory):
    async with factory.begin() as db:
        rows=list(await db.scalars(select(Diagnosis).where(Diagnosis.status=='running',
            Diagnosis.started_at < datetime.now(timezone.utc)-timedelta(seconds=660)).with_for_update(skip_locked=True)))
        for row in rows:
            job=await db.get(Job,row.job_id)
            await SQLAlchemyDiagnosisRepository(db).fail(job.user_id,row.id,'timeout')
            job.status='failed'
        return len(rows)


async def run_next(factory):
    async with factory.begin() as db:
        row=await db.scalar(select(Diagnosis).where(Diagnosis.schema_version=='1.0',Diagnosis.status=='pending')
            .order_by(Diagnosis.created_at).with_for_update(skip_locked=True).limit(1))
        if row is None:return False
        job=await db.get(Job,row.job_id)
        ident,owner=row.id,job.user_id
        from app.models.network_spec import NetworkSpecVersion
        version=await db.get(NetworkSpecVersion,(row.spec_id,row.spec_version))
        dep=await db.get(Deployment,row.deployment_id)
        repo=SQLAlchemyDiagnosisRepository(db)
        try:
            if dep.status not in ('running','failed'):raise ValueError('Deployment unavailable')
            if dep.diagnosis_inventory != row.request_snapshot.get('vms'):
                raise ValueError('Runtime inventory changed after enqueue')
            request=DiagnosisRequest(deployment_id=row.deployment_id,job_id=row.job_id,spec_id=row.spec_id,
                spec_version=row.spec_version,spec=version.spec_data,purpose=row.purpose,
                include_peer_checks=row.include_peer_checks,failure=row.request_snapshot)
            await repo.start(owner,ident)
            job.status='running'
        except ValueError:
            await repo.fail(owner,ident,'execution_failed');job.status='failed';return True
    async def progress(evidence):
        async with factory.begin() as db:
            repo=SQLAlchemyDiagnosisRepository(db)
            row=await repo.get(owner,ident)
            if row is None or row.status!='running':
                raise asyncio.CancelledError()
            await repo.record_evidence(owner,ident,evidence)
    task=None
    try:
        settings=model_settings()
        task=asyncio.create_task(DiagnosisAgent(SkynetClient(settings),allow_active_probes=True,on_evidence=progress).run(request))
        while not task.done():
            await asyncio.wait({task},timeout=.5)
            async with factory.begin() as db:
                current=await SQLAlchemyDiagnosisRepository(db).get(owner,ident)
                if current is None or current.status!='running':
                    task.cancel();await asyncio.gather(task,return_exceptions=True);return True
        result=await task
        async with factory.begin() as db:
            repo=SQLAlchemyDiagnosisRepository(db)
            current=await repo.get(owner,ident)
            if current.status=='running':
                await repo.complete(owner,ident,result)
                (await db.get(Job,current.job_id)).status='succeeded'
    except BaseException as error:
        if task:
            task.cancel();await asyncio.gather(task,return_exceptions=True)
        async with factory.begin() as db:
            repo=SQLAlchemyDiagnosisRepository(db)
            current=await repo.get(owner,ident)
            if current and current.status=='running':
                await repo.fail(owner,ident,'execution_failed')
                (await db.get(Job,current.job_id)).status='failed'
        if isinstance(error,(asyncio.CancelledError,KeyboardInterrupt,SystemExit)):raise
    return True
