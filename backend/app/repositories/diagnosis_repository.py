"""Owner-scoped, append-only evidence and immutable terminal Diagnosis results.

This repository flushes but never commits, changes job/deployment state, or runs tools.
The caller supplies a trusted worker result and owns the transaction.
"""
import json
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.deployment import Deployment
from app.models.diagnosis import Diagnosis
from app.models.job import Job, JobStep
from app.models.network_spec import NetworkSpecModel, NetworkSpecVersion
from shared.diagnosis_safety import scrub
from shared.interfaces.diagnosis_repository import DiagnosisAccessError, DiagnosisConflictError
from shared.models.diagnosis import DiagnosisRequest, DiagnosisResult
from shared.models.diagnosis_record import DiagnosisRecord, PartialDiagnosisResult
from shared.models.network_spec import NetworkSpec


def _prepared_payload(value, model):
    parsed = model.model_validate_json(value.model_dump_json())
    encoded = json.dumps(scrub(parsed.model_dump(mode='json')), ensure_ascii=False, allow_nan=False)
    if len(encoded.encode()) > 262144:
        raise DiagnosisConflictError('Result size limit exceeded.')
    return model.model_validate_json(encoded)


class SQLAlchemyDiagnosisRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    def _query(self, user_id):
        return (select(Diagnosis).join(Deployment, Deployment.id == Diagnosis.deployment_id)
                .join(NetworkSpecModel, NetworkSpecModel.id == Deployment.spec_id)
                .join(Job, Job.id == Diagnosis.job_id)
                .where(Deployment.user_id == user_id,
                       NetworkSpecModel.user_id == user_id, Job.user_id == user_id))

    async def _owned(self, user_id, diagnosis_id, *, lock=False):
        query = self._query(user_id).where(Diagnosis.id == diagnosis_id)
        if lock:
            query = query.with_for_update(of=Diagnosis, nowait=True).execution_options(populate_existing=True)
        row = await self.db.scalar(query)
        if row is None:
            raise DiagnosisAccessError('Diagnosis or deployment unavailable.')
        return row

    async def _context(self, row, *, lock=False):
        query = select(Job).where(Job.id == row.job_id)
        if lock:
            query = query.with_for_update(nowait=True)
        job = await self.db.scalar(query.execution_options(populate_existing=True))
        deployment = await self.db.get(Deployment, row.deployment_id, populate_existing=True, with_for_update=lock)
        return job, deployment

    async def _view(self, row):
        job, deployment = await self._context(row)
        error_code = None
        if job.status == 'failed':
            error_code = await self.db.scalar(select(JobStep.error).where(
                JobStep.job_id == job.id, JobStep.position == 0))
            if error_code not in ('cancelled', 'timeout', 'execution_failed'):
                error_code = 'execution_failed'
        complete = 'outcome' in row.result
        payload = (DiagnosisResult if complete else PartialDiagnosisResult).model_validate_json(json.dumps(row.result))
        return DiagnosisRecord(id=row.id, deployment_id=row.deployment_id, job_id=row.job_id,
            spec_id=deployment.spec_id, spec_version=deployment.version, status=job.status,
            with_rag=job.input.get('with_rag', False),
            created_at=row.created_at, evidence=payload.evidence, error_code=error_code, result=payload if complete else None)

    async def _deployment(self, user_id, deployment_id):
        row = await self.db.scalar(select(Deployment).join(NetworkSpecModel, NetworkSpecModel.id == Deployment.spec_id)
            .where(Deployment.id == deployment_id, Deployment.user_id == user_id, NetworkSpecModel.user_id == user_id))
        if row is None:
            raise DiagnosisAccessError('Diagnosis or deployment unavailable.')
        return row

    async def create(self, user_id: UUID, request: DiagnosisRequest) -> DiagnosisRecord:
        request = DiagnosisRequest.model_validate_json(request.model_dump_json())
        # One job/attempt. Serialize creation, including concurrent idempotent retries.
        job = await self.db.scalar(select(Job).where(Job.id == request.job_id, Job.user_id == user_id)
                                   .with_for_update(nowait=True).execution_options(populate_existing=True))
        if job is None:
            raise DiagnosisAccessError('Diagnosis or deployment unavailable.')
        if job.type != 'diagnosis':
            raise DiagnosisConflictError('A Diagnosis job is required.')
        deployment = await self._deployment(user_id, request.deployment_id)
        if (deployment.spec_id, deployment.version) != (request.spec_id, request.spec_version):
            raise DiagnosisConflictError('Deployment revision does not match request.')
        version = await self.db.get(NetworkSpecVersion, (request.spec_id, request.spec_version))
        if version is None or NetworkSpec.model_validate(version.spec_data) != request.spec:
            raise DiagnosisConflictError('Stored revision does not match request.')
        row = await self.db.scalar(select(Diagnosis).where(Diagnosis.job_id == request.job_id))
        if row is not None:
            await self._owned(user_id, row.id)
            if row.deployment_id != request.deployment_id:
                raise DiagnosisConflictError('Conflicting diagnosis request replay.')
            return await self._view(row)
        if job.status not in ('pending', 'running'):
            raise DiagnosisConflictError('An active Diagnosis job is required.')
        row = Diagnosis(deployment_id=request.deployment_id, job_id=request.job_id, result={'evidence': []})
        self.db.add(row)
        await self.db.flush()
        return await self._view(row)

    async def get(self, user_id: UUID, diagnosis_id: UUID) -> DiagnosisRecord | None:
        row = await self.db.scalar(self._query(user_id).where(Diagnosis.id == diagnosis_id))
        return await self._view(row) if row is not None else None

    async def list_for_deployment(self, user_id, deployment_id, *, limit=20, offset=0):
        if type(limit) is not int or not 1 <= limit <= 100 or type(offset) is not int or not 0 <= offset <= 10000:
            raise ValueError('Invalid pagination.')
        await self._deployment(user_id, deployment_id)
        rows = (await self.db.scalars(self._query(user_id).where(Diagnosis.deployment_id == deployment_id)
            .order_by(Diagnosis.created_at.desc(), Diagnosis.id.desc()).limit(limit).offset(offset))).all()
        return [await self._view(row) for row in rows]

    def _preserve_prefix(self, row, items):
        current = row.result['evidence']
        if [item.model_dump(mode='json') for item in items[:len(current)]] != current:
            raise DiagnosisConflictError('Evidence snapshots must preserve the stored prefix.')

    async def record_evidence(self, user_id, diagnosis_id, evidence):
        payload = _prepared_payload(PartialDiagnosisResult(evidence=evidence), PartialDiagnosisResult)
        row = await self._owned(user_id, diagnosis_id, lock=True)
        job, _ = await self._context(row, lock=True)
        if row.result == payload.model_dump(mode='json'):
            return await self._view(row)
        if job.status != 'running' or 'outcome' in row.result:
            raise DiagnosisConflictError('Evidence requires a running job without a completed result.')
        self._preserve_prefix(row, payload.evidence)
        row.result = payload.model_dump(mode='json')
        await self.db.flush()
        return await self._view(row)

    async def complete(self, user_id, diagnosis_id, result):
        result = _prepared_payload(result, DiagnosisResult)
        row = await self._owned(user_id, diagnosis_id, lock=True)
        job, deployment = await self._context(row, lock=True)
        if ((row.deployment_id, row.job_id, deployment.spec_id, deployment.version)
                != (result.deployment_id, result.job_id, result.spec_id, result.spec_version)):
            raise DiagnosisConflictError('Result identity does not match diagnosis.')
        data = result.model_dump(mode='json')
        if 'outcome' in row.result:
            # Compare validated values: older records may omit newly optional fields.
            if DiagnosisResult.model_validate(row.result).model_dump(mode='json') == data:
                return await self._view(row)
            raise DiagnosisConflictError('Terminal result is immutable.')
        if job.status != 'running':
            raise DiagnosisConflictError('Completion requires a running job.')
        self._preserve_prefix(row, result.evidence)
        row.result = data
        await self.db.flush()
        return await self._view(row)
