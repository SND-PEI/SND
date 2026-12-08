"""Authenticated persisted Diagnosis queries; no client-supplied runtime targets."""
from fastapi import APIRouter, HTTPException, Query
from app.api.dependencies import DB, CurrentUser, resource_id
from app.repositories.diagnosis_repository import SQLAlchemyDiagnosisRepository
from shared.interfaces.diagnosis_repository import DiagnosisAccessError
from shared.models.diagnosis_record import DiagnosisRecord

router = APIRouter(tags=['Diagnoses'])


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


from pydantic import Field
from sqlalchemy import select
from shared.models.network_spec import ContractModel
from app.models.deployment import Deployment
from app.models.diagnosis import Diagnosis
from app.models.job import Job
from shared.models.diagnosis import DiagnosisRequest
from shared.interfaces.diagnosis_repository import DiagnosisConflictError


class DiagnosisOptions(ContractModel):
    include_peer_checks: bool = Field(default=False, strict=True)


@router.post('/deployments/{deployment_id}/diagnoses',status_code=202,response_model=DiagnosisRecord)
async def start_diagnosis(deployment_id: str, data: DiagnosisOptions, db: DB, user: CurrentUser):
    from app.api.dependencies import owned
    deployment=await owned(db,Deployment,deployment_id,user.id)
    await db.scalar(select(Deployment).where(Deployment.id==deployment.id).with_for_update())
    if deployment.status not in ('running','failed'):
        raise HTTPException(409,'Deployment is not available for diagnosis')
    if await db.scalar(select(Diagnosis.id).where(Diagnosis.deployment_id==deployment.id,Diagnosis.status.in_(('pending','running')))):
        raise HTTPException(409,'A diagnosis is already active')
    # Inventory comes exclusively from a trusted provisioner snapshot stored on the deployment.
    if not deployment.diagnosis_inventory:
        raise HTTPException(409,'Deployment runtime inventory is unavailable')
    from app.models.network_spec import NetworkSpecVersion
    version=await db.get(NetworkSpecVersion,(deployment.spec_id,deployment.version))
    job=Job(user_id=user.id,type='diagnosis');db.add(job);await db.flush()
    try:
        request=DiagnosisRequest(deployment_id=deployment.id,job_id=job.id,spec_id=deployment.spec_id,
            spec_version=deployment.version,spec=version.spec_data,purpose='health_check',include_peer_checks=data.include_peer_checks,
            failure=dict(status='ok' if deployment.status=='running' else 'not_working',vms=deployment.diagnosis_inventory,
                         error_lines=deployment.error_lines))
        return await SQLAlchemyDiagnosisRepository(db).create(user.id,request)
    except (ValueError,AttributeError):
        raise HTTPException(409,'Deployment context is invalid') from None


@router.post('/diagnoses/{diagnosis_id}/cancel',response_model=DiagnosisRecord)
async def cancel_diagnosis(diagnosis_id: str, db: DB, user: CurrentUser):
    repo=SQLAlchemyDiagnosisRepository(db)
    row=await repo.get(user.id,resource_id(diagnosis_id))
    if row is None:raise HTTPException(404,'Resource not found')
    try:
        row=await repo.cancel(user.id,row.id)
    except DiagnosisConflictError:
        raise HTTPException(409,'Diagnosis is already complete') from None
    (await db.get(Job,row.job_id)).status='failed'
    return row
