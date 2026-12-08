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
