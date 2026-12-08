"""Owner-scoped, append-only evidence and immutable terminal Diagnosis results.

This repository flushes but never commits, changes job/deployment state, or runs tools.
The caller supplies a trusted worker result and owns the transaction.
"""
import json
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.deployment import Deployment
from app.models.diagnosis import Diagnosis, DiagnosisEvidence as EvidenceRow
from app.models.job import Job
from app.models.network_spec import NetworkSpecModel, NetworkSpecVersion
from shared.diagnosis_safety import bounded, scrub, MAX_OUTPUT_BYTES
from shared.interfaces.diagnosis_repository import DiagnosisAccessError, DiagnosisConflictError
from shared.models.diagnosis import DiagnosisRequest, DiagnosisResult, DiagnosisEvidence
from shared.models.diagnosis_record import DiagnosisRecord, FailureCode
from shared.models.network_spec import NetworkSpec

MAX_EVIDENCE = 13  # Initial deployment observation plus twelve remote attempts.


def _prepared_evidence(items):
    if len(items) > MAX_EVIDENCE:
        raise DiagnosisConflictError('Evidence limit exceeded.')
    result = []
    for item in items:
        data = DiagnosisEvidence.model_validate_json(item.model_dump_json()).model_dump(mode='json')
        # Reject oversized evidence rather than truncate measurements or invalidate a cause silently.
        if len(json.dumps(data['output'], ensure_ascii=False, allow_nan=False).encode()) > MAX_OUTPUT_BYTES:
            raise DiagnosisConflictError('Evidence output limit exceeded.')
        clean = scrub(data)
        if len(json.dumps(clean['output'], ensure_ascii=False, allow_nan=False).encode()) > MAX_OUTPUT_BYTES:
            raise DiagnosisConflictError('Evidence output limit exceeded.')
        if len(json.dumps(clean, ensure_ascii=False, allow_nan=False).encode()) > 65536:
            raise DiagnosisConflictError('Evidence record limit exceeded.')
        parsed = DiagnosisEvidence.model_validate_json(json.dumps(clean, allow_nan=False))
        if len(parsed.id) > 128:
            raise DiagnosisConflictError('Evidence identifier limit exceeded.')
        result.append(parsed)
    if len({item.id for item in result}) != len(result):
        raise DiagnosisConflictError('Evidence identifiers must be unique.')
    return result


def _prepared_result(result):
    result = DiagnosisResult.model_validate_json(result.model_dump_json())
    if len(result.summary) > 4000 or (result.cause is not None and len(result.cause) > 4000):
        raise DiagnosisConflictError('Result text limit exceeded.')
    data = scrub(result.model_dump(mode='json'))
    data['evidence'] = [item.model_dump(mode='json') for item in _prepared_evidence(result.evidence)]
    encoded = json.dumps(data, ensure_ascii=False, allow_nan=False)
    if len(encoded.encode()) > 262144:
        raise DiagnosisConflictError('Result size limit exceeded.')
    clean = DiagnosisResult.model_validate_json(encoded)
    by_id = {item.id: item for item in clean.evidence}
    if any((by_id[ref].result is not None and by_id[ref].result.status in ('unavailable', 'not_applicable'))
           or (isinstance(by_id[ref].output, dict) and 'error' in by_id[ref].output)
           for ref in clean.cause_evidence_ids):
        raise DiagnosisConflictError('Cause requires usable evidence.')
    return clean


class SQLAlchemyDiagnosisRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    def _query(self, user_id):
        return (select(Diagnosis).join(Deployment, Deployment.id == Diagnosis.deployment_id)
                .join(NetworkSpecModel, NetworkSpecModel.id == Diagnosis.spec_id)
                .join(Job, Job.id == Diagnosis.job_id)
                .where(Diagnosis.schema_version == '1.0', Deployment.user_id == user_id,
                       NetworkSpecModel.user_id == user_id, Job.user_id == user_id))

    async def _owned(self, user_id, diagnosis_id, *, lock=False):
        query = self._query(user_id).where(Diagnosis.id == diagnosis_id)
        if lock:
            query = query.with_for_update(of=Diagnosis, nowait=True)
        row = await self.db.scalar(query)
        if row is None:
            raise DiagnosisAccessError('Diagnosis or deployment unavailable.')
        return row

    async def _evidence(self, row):
        rows = (await self.db.scalars(select(EvidenceRow).where(EvidenceRow.diagnosis_id == row.id)
                                      .order_by(EvidenceRow.position))).all()
        try:
            return [DiagnosisEvidence.model_validate_json(json.dumps(item.payload, allow_nan=False)) for item in rows]
        except (ValueError, TypeError):
            raise DiagnosisConflictError('Stored evidence is invalid.') from None

    async def _view(self, row):
        evidence = await self._evidence(row)
        result = None
        if row.status == 'succeeded':
            result = DiagnosisResult(deployment_id=row.deployment_id, job_id=row.job_id,
                spec_id=row.spec_id, spec_version=row.spec_version, health=row.health, outcome=row.outcome,
                summary=row.summary, cause=row.cause, evidence=evidence, cause_evidence_ids=row.cause_evidence_ids, **(row.knowledge or {}))
        return DiagnosisRecord(id=row.id, deployment_id=row.deployment_id, job_id=row.job_id,
            spec_id=row.spec_id, spec_version=row.spec_version, status=row.status, purpose=row.purpose,
            include_peer_checks=row.include_peer_checks, created_at=row.created_at, started_at=row.started_at,
            finished_at=row.finished_at, error_code=row.error_code, evidence=evidence, result=result)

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
                                   .with_for_update(nowait=True))
        if job is None:
            raise DiagnosisAccessError('Diagnosis or deployment unavailable.')
        deployment = await self._deployment(user_id, request.deployment_id)
        if (deployment.spec_id, deployment.version) != (request.spec_id, request.spec_version):
            raise DiagnosisConflictError('Deployment revision does not match request.')
        version = await self.db.get(NetworkSpecVersion, (request.spec_id, request.spec_version))
        if version is None or NetworkSpec.model_validate(version.spec_data) != request.spec:
            raise DiagnosisConflictError('Stored revision does not match request.')
        snapshot = bounded(request.failure.model_dump(mode='json'))
        row = await self.db.scalar(select(Diagnosis).where(Diagnosis.job_id == request.job_id, Diagnosis.schema_version == '1.0'))
        if row is not None:
            await self._owned(user_id, row.id)
            if ((row.deployment_id, row.spec_id, row.spec_version, row.purpose, row.include_peer_checks, row.request_snapshot)
                    != (request.deployment_id, request.spec_id, request.spec_version, request.purpose,
                        request.include_peer_checks, snapshot)):
                raise DiagnosisConflictError('Conflicting diagnosis request replay.')
            return await self._view(row)
        row = Diagnosis(schema_version='1.0', deployment_id=request.deployment_id, job_id=request.job_id,
            spec_id=request.spec_id, spec_version=request.spec_version, status='pending', purpose=request.purpose,
            include_peer_checks=request.include_peer_checks, request_snapshot=snapshot, cause_evidence_ids=[])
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

    async def start(self, user_id, diagnosis_id):
        row = await self._owned(user_id, diagnosis_id, lock=True)
        if row.status == 'pending':
            row.status, row.started_at = 'running', datetime.now(timezone.utc)
            await self.db.flush()
        elif row.status != 'running':
            raise DiagnosisConflictError('Only a pending diagnosis can start.')
        return await self._view(row)

    async def _save_evidence(self, row, items):
        current = await self._evidence(row)
        if items[:len(current)] != current:
            raise DiagnosisConflictError('Evidence snapshots must preserve the stored prefix.')
        for position, item in enumerate(items[len(current):], start=len(current)):
            self.db.add(EvidenceRow(diagnosis_id=row.id, tool=item.tool, evidence_key=item.id,
                                   position=position, payload=item.model_dump(mode='json')))

    async def record_evidence(self, user_id, diagnosis_id, evidence):
        items = _prepared_evidence(evidence)
        row = await self._owned(user_id, diagnosis_id, lock=True)
        if row.status != 'running':
            raise DiagnosisConflictError('Evidence requires a running diagnosis.')
        await self._save_evidence(row, items)
        await self.db.flush()
        return await self._view(row)

    async def complete(self, user_id, diagnosis_id, result):
        result = _prepared_result(result)
        row = await self._owned(user_id, diagnosis_id, lock=True)
        if ((row.deployment_id, row.job_id, row.spec_id, row.spec_version)
                != (result.deployment_id, result.job_id, result.spec_id, result.spec_version)):
            raise DiagnosisConflictError('Result identity does not match diagnosis.')
        if row.status == 'succeeded':
            view = await self._view(row)
            if view.result == result:
                return view
            raise DiagnosisConflictError('Terminal result is immutable.')
        if row.status != 'running':
            raise DiagnosisConflictError('Completion requires a running diagnosis.')
        await self._save_evidence(row, result.evidence)
        row.status, row.finished_at = 'succeeded', datetime.now(timezone.utc)
        row.health, row.outcome, row.summary = result.health, result.outcome, result.summary
        row.cause, row.cause_evidence_ids = result.cause, list(result.cause_evidence_ids)
        row.knowledge = dict(knowledge_sources=[s.model_dump(mode='json') for s in result.knowledge_sources], knowledge_reference_ids=list(result.knowledge_reference_ids))
        await self.db.flush()
        return await self._view(row)

    async def _terminate(self, user_id, diagnosis_id, state, code, evidence):
        items = _prepared_evidence(evidence) if evidence is not None else None
        row = await self._owned(user_id, diagnosis_id, lock=True)
        if row.status in ('succeeded', 'failed', 'cancelled'):
            view = await self._view(row)
            if row.status == state and row.error_code == code and (items is None or view.evidence == items):
                return view
            raise DiagnosisConflictError('Terminal diagnosis is immutable.')
        if items is not None:
            await self._save_evidence(row, items)
        row.status, row.error_code, row.finished_at = state, code, datetime.now(timezone.utc)
        await self.db.flush()
        return await self._view(row)

    async def fail(self, user_id, diagnosis_id, code: FailureCode, *, evidence=None):
        if code not in ('execution_failed', 'timeout'):
            raise ValueError('Unknown failure code.')
        return await self._terminate(user_id, diagnosis_id, 'failed', code, evidence)

    async def cancel(self, user_id, diagnosis_id, *, evidence=None):
        return await self._terminate(user_id, diagnosis_id, 'cancelled', 'cancelled', evidence)
