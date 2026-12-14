"""Authenticated persisted Diagnosis queries; no client-supplied runtime targets."""
from fastapi import APIRouter, HTTPException, Query, Response
from app.api.dependencies import DB, CurrentUser, resource_id
from app.repositories.diagnosis_repository import SQLAlchemyDiagnosisRepository
from shared.interfaces.diagnosis_repository import DiagnosisAccessError
from shared.models.diagnosis_record import DiagnosisRecord

router = APIRouter(tags=['Diagnoses'])


@router.get('/diagnoses/{diagnosis_id}/report', response_class=Response,
            summary='Open the detailed diagnosis report',
            responses={200: {'content': {'text/markdown': {}}}})
async def diagnosis_report(diagnosis_id: str, db: DB, user: CurrentUser):
    from starlette.concurrency import run_in_threadpool
    from app.services.diagnosis_markdown import build_diagnosis_markdown
    row = await SQLAlchemyDiagnosisRepository(db).get(user.id, resource_id(diagnosis_id))
    if row is None:
        raise HTTPException(404, 'Resource not found')
    content = await run_in_threadpool(build_diagnosis_markdown, row)
    return Response(content, media_type='text/markdown', headers={
        'Content-Disposition': f'inline; filename="snd-diagnosis-{row.id}.md"',
        'Cache-Control': 'no-store',
        'X-Content-Type-Options': 'nosniff',
    })


@router.get('/diagnoses/{diagnosis_id}', response_model=DiagnosisRecord,
            summary='Read an owned diagnosis and its actual evidence')
async def get_diagnosis(diagnosis_id: str, db: DB, user: CurrentUser):
    row = await SQLAlchemyDiagnosisRepository(db).get(user.id, resource_id(diagnosis_id))
    if row is None:
        raise HTTPException(404, 'Resource not found')
    return row


@router.get('/deployments/{deployment_id}/diagnoses', response_model=list[DiagnosisRecord],
            summary='List owned deployment diagnoses')
async def list_diagnoses(deployment_id: str, db: DB, user: CurrentUser,
                         limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0, le=10000)):
    try:
        return await SQLAlchemyDiagnosisRepository(db).list_for_deployment(
            user.id, resource_id(deployment_id), limit=limit, offset=offset)
    except DiagnosisAccessError:
        raise HTTPException(404, 'Resource not found') from None


from sqlalchemy import select
from shared.models.network_spec import ContractModel
from app.models.deployment import Deployment
from app.models.diagnosis import Diagnosis
from app.models.job import Job, JobStep
from app.diagnosis_worker import build_request, inventory


from pydantic import Field


class DiagnosisOptions(ContractModel):
    with_rag: bool = Field(default=False, strict=True)


@router.post('/deployments/{deployment_id}/diagnoses', status_code=202, response_model=DiagnosisRecord)
async def start_diagnosis(deployment_id: str, data: DiagnosisOptions, db: DB, user: CurrentUser):
    from app.api.dependencies import owned
    deployment = await owned(db, Deployment, deployment_id, user.id)
    deployment = await db.scalar(select(Deployment).where(Deployment.id == deployment.id)
                                 .with_for_update().execution_options(populate_existing=True))
    if deployment.status not in ('running', 'failed'):
        raise HTTPException(409, 'Deployment is not available for diagnosis')
    active = select(Diagnosis.id).join(Job, Job.id == Diagnosis.job_id).where(
        Diagnosis.deployment_id == deployment.id, Job.status.in_(('pending', 'running')))
    if await db.scalar(active):
        raise HTTPException(409, 'A diagnosis is already active')
    vms = await inventory(db, deployment.id)
    if not vms:
        raise HTTPException(409, 'Deployment runtime inventory is unavailable')
    job = Job(user_id=user.id, type='diagnosis', input={
        'with_rag': data.with_rag, 'spec_id': str(deployment.spec_id), 'spec_version': deployment.version, 'vms': vms})
    db.add(job)
    await db.flush()
    try:
        request = await build_request(db, job, deployment)
        return await SQLAlchemyDiagnosisRepository(db).create(user.id, request)
    except (ValueError, AttributeError):
        raise HTTPException(409, 'Deployment context is invalid') from None


@router.post('/diagnoses/{diagnosis_id}/cancel', response_model=DiagnosisRecord)
async def cancel_diagnosis(diagnosis_id: str, db: DB, user: CurrentUser):
    repo = SQLAlchemyDiagnosisRepository(db)
    row = await repo.get(user.id, resource_id(diagnosis_id))
    if row is None:
        raise HTTPException(404, 'Resource not found')
    job = await db.scalar(select(Job).where(Job.id == row.job_id).with_for_update()
                          .execution_options(populate_existing=True))
    if job.status not in ('pending', 'running'):
        raise HTTPException(409, 'Diagnosis is already complete')
    job.status = 'failed'
    step = await db.scalar(select(JobStep).where(JobStep.job_id == job.id, JobStep.position == 0))
    if step is None:
        step = JobStep(job_id=job.id, position=0, name='diagnosis')
        db.add(step)
    step.status, step.error = 'failed', 'cancelled'
    await db.flush()
    return await repo.get(user.id, row.id)
