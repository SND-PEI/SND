"""Real PostgreSQL lifecycle, ownership, JSON measurements and transaction tests.

Uses only TEST_DATABASE_URL; every normal test rolls back all seeded rows.
"""
import asyncio
import json
import os
from copy import deepcopy
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import select, func, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.models.user import User
from app.models.job import Job
from app.models.network_spec import NetworkSpecModel, NetworkSpecVersion
from app.models.deployment import Deployment
from app.models.diagnosis import Diagnosis, FixProposal
from app.repositories.diagnosis_repository import SQLAlchemyDiagnosisRepository
from shared.interfaces.diagnosis_repository import DiagnosisAccessError, DiagnosisConflictError
from shared.models.diagnosis import DiagnosisRequest, DiagnosisResult, DiagnosisEvidence, DiagnosticTestResult, Measurement, TestCoverage as Coverage

URL=os.environ.get('TEST_DATABASE_URL')
pytestmark=pytest.mark.skipif(not URL,reason='TEST_DATABASE_URL is not set')


async def seed(db):
    owner,other=uuid4(),uuid4()
    db.add_all([User(id=i,email=f'{i}@example.test',password_hash='test') for i in (owner,other)])
    await db.flush()
    job=Job(user_id=owner,type='diagnosis')
    spec=NetworkSpecModel(user_id=owner)
    db.add_all([job,spec]);await db.flush()
    raw=json.loads(Path('shared/examples/scenarios/s1.json').read_text())
    raw['revision']=1
    db.add(NetworkSpecVersion(spec_id=spec.id,version=1,spec_data=raw,status='validated'))
    await db.flush()
    deployment=Deployment(user_id=owner,spec_id=spec.id,version=1,status='running')
    db.add(deployment);await db.flush()
    request=DiagnosisRequest(deployment_id=deployment.id,job_id=job.id,spec_id=spec.id,spec_version=1,
        spec=raw,failure=dict(status='not_working',vms=[dict(role='all',vmid=130,ip='10.0.0.5')]))
    return owner,other,request


def run(action):
    async def scenario():
        engine=create_async_engine(URL,poolclass=NullPool)
        try:
            async with AsyncSession(engine,expire_on_commit=False) as db:
                try:
                    owner,other,request=await seed(db)
                    return await action(db,SQLAlchemyDiagnosisRepository(db),owner,other,request)
                finally:await db.rollback()
        finally:await engine.dispose()
    return asyncio.run(scenario())


def evidence():
    return [DiagnosisEvidence(id='e1',tool='iperf',vm_role='all',output=dict(protocol='udp',password='private-value'),
        result=DiagnosticTestResult(status='pass',detail='Measured, no threshold',targets=['UE1->UE2/internet'],
        measurements=[Measurement(name='received_bitrate',value=900000.0,unit='bps'),Measurement(name='jitter',value=.5,unit='ms')],
        coverage=Coverage(strategy='single',requested=1,executed=1)))]


def result(request,items=None):
    return DiagnosisResult(deployment_id=request.deployment_id,job_id=request.job_id,spec_id=request.spec_id,
        spec_version=1,health='unhealthy',outcome='diagnosed',summary='Observação de rede; password=private-value',
        cause='Falha observada',evidence=evidence() if items is None else items,cause_evidence_ids=['e1'])


async def running(db, repo, owner, request):
    row = await repo.create(owner, request)
    job = await db.get(Job, request.job_id)
    job.status = 'running'
    await db.flush()
    return row


def test_roundtrip_order_redaction_idempotency_and_job_state():
    async def action(db, repo, owner, other, request):
        row = await running(db, repo, owner, request)
        assert (await repo.create(owner, request)).id == row.id
        items = evidence() + [evidence()[0].model_copy(update={'id': 'e2'})]
        partial = await repo.record_evidence(owner, row.id, items)
        assert partial.result is None and [e.id for e in partial.evidence] == ['e1', 'e2']
        saved = await repo.complete(owner, row.id, result(request, items))
        assert saved.status == 'running'  # The repository never transitions jobs.
        assert saved.result.evidence[0].result.measurements[0].value == 900000.0
        assert 'private-value' not in saved.model_dump_json()
        assert await repo.complete(owner, row.id, result(request, items)) == saved
        assert await repo.get(owner, row.id) == saved
        assert [x.id for x in await repo.list_for_deployment(owner, request.deployment_id)] == [row.id]
        raw = await db.get(Diagnosis, row.id)
        assert raw.result == saved.result.model_dump(mode='json')
        assert await db.scalar(select(func.count()).select_from(FixProposal)) == 0
        saved.result.evidence.clear()
        assert len((await repo.get(owner, row.id)).evidence) == 2
    run(action)


def test_owner_isolation_and_associations():
    async def action(db, repo, owner, other, request):
        row = await running(db, repo, owner, request)
        assert await repo.get(other, row.id) is None
        for call in (lambda: repo.create(other, request),
                     lambda: repo.record_evidence(other, row.id, evidence()),
                     lambda: repo.complete(other, row.id, result(request)),
                     lambda: repo.list_for_deployment(other, request.deployment_id)):
            with pytest.raises(DiagnosisAccessError):
                await call()
        with pytest.raises(DiagnosisConflictError):
            await repo.complete(owner, row.id, result(request).model_copy(update={'job_id': uuid4()}))
        deployment = await db.get(Deployment, request.deployment_id)
        deployment.user_id = other
        await db.flush()
        assert await repo.get(owner, row.id) is None
    run(action)


@pytest.mark.parametrize('interruption', ['failure', 'timeout', 'cancelled'])
def test_partial_evidence_survives_interruption(interruption):
    async def action(db, repo, owner, other, request):
        row = await running(db, repo, owner, request)
        saved = await repo.record_evidence(owner, row.id, evidence())
        from app.models.job import JobStep
        job = await db.get(Job, request.job_id)
        job.status = 'failed'
        db.add(JobStep(job_id=job.id, position=0, name='diagnosis', status='failed', error=interruption))
        await db.flush()
        view = await repo.get(owner, row.id)
        assert view.status == 'failed' and view.result is None and view.evidence == saved.evidence
        with pytest.raises(DiagnosisConflictError):
            await repo.complete(owner, row.id, result(request))
        with pytest.raises(DiagnosisConflictError):
            await repo.record_evidence(owner, row.id, [])
    run(action)


@pytest.mark.parametrize('health,outcome', [('healthy','healthy'), ('healthy','inconclusive'), ('unknown','inconclusive'), ('unhealthy','diagnosed')])
def test_completed_outcomes(health, outcome):
    async def action(db, repo, owner, other, request):
        row = await running(db, repo, owner, request)
        data = result(request).model_dump(mode='json')
        data.update(health=health, outcome=outcome)
        if outcome != 'diagnosed':
            data.update(cause=None, cause_evidence_ids=[])
        saved = await repo.complete(owner, row.id, DiagnosisResult.model_validate_json(json.dumps(data)))
        assert saved.result.health == health and saved.result.outcome == outcome
    run(action)


def test_revision_validation_and_one_record_per_job():
    async def action(db, repo, owner, other, request):
        bad = request.model_copy(deep=True)
        bad.spec.revision = 2
        bad.spec_version = 2
        with pytest.raises(DiagnosisConflictError):
            await repo.create(owner, bad)
        row = await repo.create(owner, request)
        with pytest.raises(DBAPIError):
            async with db.begin_nested():
                db.add(Diagnosis(job_id=request.job_id, deployment_id=request.deployment_id, result={'evidence': []}))
                await db.flush()
        assert (await repo.create(owner, request)).id == row.id
    run(action)


def test_conflicting_snapshots_terminal_immutability_and_payload_limit():
    async def action(db, repo, owner, other, request):
        row = await running(db, repo, owner, request)
        await repo.record_evidence(owner, row.id, evidence())
        with pytest.raises(DiagnosisConflictError):
            await repo.record_evidence(owner, row.id, [])
        huge = evidence()[0].model_copy(update={'output': {'data': 'x' * 262145}})
        with pytest.raises(DiagnosisConflictError):
            await repo.record_evidence(owner, row.id, [huge])
        await repo.complete(owner, row.id, result(request))
        with pytest.raises(DiagnosisConflictError):
            await repo.complete(owner, row.id, result(request).model_copy(update={'summary': 'changed'}))
        with pytest.raises(DiagnosisConflictError):
            await repo.record_evidence(owner, row.id, evidence())
    run(action)


def test_rollback_restores_partial_result():
    async def action(db, repo, owner, other, request):
        row = await running(db, repo, owner, request)
        identity = row.id
        with pytest.raises(RuntimeError):
            async with db.begin_nested():
                await repo.complete(owner, identity, result(request))
                raise RuntimeError('caller rollback')
        db.expire_all()
        assert (await repo.get(owner, identity)).result is None
    run(action)


def test_concurrent_writes_are_serialized():
    async def scenario():
        engine = create_async_engine(URL, poolclass=NullPool)
        try:
            async with AsyncSession(engine, expire_on_commit=False) as first:
                owner, other, request = await seed(first)
                repo = SQLAlchemyDiagnosisRepository(first)
                row = await running(first, repo, owner, request)
                await first.commit()
                try:
                    await repo.record_evidence(owner, row.id, evidence())
                    async with AsyncSession(engine) as second:
                        with pytest.raises(DBAPIError):
                            await SQLAlchemyDiagnosisRepository(second).complete(owner, row.id, result(request))
                        await second.rollback()
                    await first.commit()
                    async with AsyncSession(engine) as second:
                        saved = await SQLAlchemyDiagnosisRepository(second).complete(owner, row.id, result(request))
                        assert saved.result is not None
                        await second.rollback()
                finally:
                    await first.rollback()
                    from sqlalchemy import delete
                    await first.execute(delete(Diagnosis).where(Diagnosis.id == row.id))
                    await first.execute(delete(Deployment).where(Deployment.id == request.deployment_id))
                    await first.execute(delete(NetworkSpecVersion).where(NetworkSpecVersion.spec_id == request.spec_id))
                    await first.execute(delete(NetworkSpecModel).where(NetworkSpecModel.id == request.spec_id))
                    await first.execute(delete(Job).where(Job.id == request.job_id))
                    await first.execute(delete(User).where(User.id.in_([owner, other])))
                    await first.commit()
        finally:
            await engine.dispose()
    asyncio.run(scenario())


def test_documentary_sources_roundtrip_without_becoming_live_evidence():
    async def action(db, repo, owner, other, request):
        from shared.models.diagnosis import KnowledgeReference
        row = await running(db, repo, owner, request)
        value = result(request)
        value.knowledge_sources = [KnowledgeReference(id='doc-1', source='guide', content='Documentary hypothesis')]
        value.knowledge_reference_ids = ['doc-1']
        await repo.complete(owner, row.id, value)
        loaded = await repo.get(owner, row.id)
        assert loaded.result.knowledge_reference_ids == ['doc-1']
        assert loaded.result.cause_evidence_ids == ['e1']
        assert await repo.get(other, row.id) is None
    run(action)
