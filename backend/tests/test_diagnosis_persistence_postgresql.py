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
from app.models.diagnosis import Diagnosis, DiagnosisEvidence as EvidenceRow, FixProposal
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


def test_exact_roundtrip_idempotent_completion_and_no_fix_proposals():
    async def action(db,repo,owner,other,request):
        row=await repo.create(owner,request)
        assert row.status=='pending' and row.started_at is None and row.result is None
        assert (await repo.create(owner,request)).id==row.id
        row=await repo.start(owner,row.id)
        assert row.status=='running' and row.started_at is not None
        saved=await repo.complete(owner,row.id,result(request))
        assert saved.status=='succeeded' and saved.finished_at is not None
        assert saved.result.evidence[0].result.measurements[0].value==900000.0
        assert saved.result.evidence[0].result.measurements[1].unit=='ms'
        assert saved.result.evidence[0].result.coverage.executed==1
        assert 'private-value' not in saved.model_dump_json()
        assert (await repo.complete(owner,row.id,result(request)))==saved
        assert (await repo.get(owner,row.id))==saved
        assert [x.id for x in await repo.list_for_deployment(owner,request.deployment_id)]==[row.id]
        assert await db.scalar(select(func.count()).select_from(FixProposal).where(FixProposal.diagnosis_id==row.id))==0
        raw=await db.scalar(select(EvidenceRow).where(EvidenceRow.diagnosis_id==row.id))
        assert raw.command is None and raw.output is None and raw.payload['id']=='e1'
        saved.result.evidence.clear()
        assert (await repo.get(owner,row.id)).result.evidence
    run(action)


def test_ownership_applies_to_reads_writes_and_all_related_context():
    async def action(db,repo,owner,other,request):
        row=await repo.create(owner,request)
        assert await repo.get(other,row.id) is None
        assert await repo.get(other,uuid4()) is None
        for action in (lambda:repo.create(other,request),lambda:repo.start(other,row.id),
                       lambda:repo.list_for_deployment(other,request.deployment_id),lambda:repo.cancel(other,row.id)):
            with pytest.raises(DiagnosisAccessError):await action()
        job=await db.get(Job,request.job_id);job.user_id=other;await db.flush()
        assert await repo.get(owner,row.id) is None
        assert await repo.list_for_deployment(owner,request.deployment_id)==[]
    run(action)


@pytest.mark.parametrize('which',['job','spec','deployment'])
def test_foreign_context_cannot_create_attempt(which):
    async def action(db,repo,owner,other,request):
        table,key=(Job,request.job_id) if which=='job' else (NetworkSpecModel,request.spec_id) if which=='spec' else (Deployment,request.deployment_id)
        target=await db.get(table,key);target.user_id=other;await db.flush()
        with pytest.raises(DiagnosisAccessError):await repo.create(owner,request)
        assert await db.scalar(select(func.count()).select_from(Diagnosis).where(Diagnosis.job_id==request.job_id))==0
    run(action)


@pytest.mark.parametrize('kind',['revision','spec','replay'])
def test_mismatched_or_mutated_revision_and_conflicting_replay(kind):
    async def action(db,repo,owner,other,request):
        if kind=='replay':
            await repo.create(owner,request);request.include_peer_checks=True
        elif kind=='revision':
            data=request.model_dump(mode='json');data['spec']['revision']=2;data['spec_version']=2
            request=DiagnosisRequest.model_validate_json(json.dumps(data))
        else:request.spec.name='different-content'
        with pytest.raises(DiagnosisConflictError):await repo.create(owner,request)
    run(action)


def test_partial_evidence_is_append_only_and_failure_preserves_it():
    async def action(db,repo,owner,other,request):
        row=await repo.create(owner,request);await repo.start(owner,row.id)
        await repo.record_evidence(owner,row.id,evidence())
        assert (await repo.record_evidence(owner,row.id,evidence())).evidence
        changed=evidence();changed[0].output={'changed':True}
        with pytest.raises(DiagnosisConflictError):await repo.record_evidence(owner,row.id,changed)
        with pytest.raises(DiagnosisConflictError):await repo.record_evidence(owner,row.id,[])
        terminal=await repo.fail(owner,row.id,'timeout')
        assert terminal.error_code=='timeout' and terminal.result is None and terminal.evidence
        assert terminal.status=='failed' and (await repo.fail(owner,row.id,'timeout'))==terminal
        with pytest.raises(DiagnosisConflictError):await repo.complete(owner,row.id,result(request))
        with pytest.raises(DiagnosisConflictError):await repo.cancel(owner,row.id)
    run(action)


def test_cancel_pending_and_terminal_transitions():
    async def action(db,repo,owner,other,request):
        row=await repo.create(owner,request)
        with pytest.raises(DiagnosisConflictError):await repo.complete(owner,row.id,result(request))
        with pytest.raises(DiagnosisConflictError):await repo.record_evidence(owner,row.id,evidence())
        cancelled=await repo.cancel(owner,row.id)
        assert cancelled.status=='cancelled' and cancelled.started_at is None and cancelled.finished_at is not None
        assert await repo.cancel(owner,row.id)==cancelled
        with pytest.raises(DiagnosisConflictError):await repo.start(owner,row.id)
        with pytest.raises(ValueError):await repo.fail(owner,row.id,'password=private-value')
    run(action)


def test_terminal_result_identity_and_content_are_immutable():
    async def action(db,repo,owner,other,request):
        row=await repo.create(owner,request);await repo.start(owner,row.id)
        wrong=result(request);wrong.job_id=uuid4()
        with pytest.raises(DiagnosisConflictError):await repo.complete(owner,row.id,wrong)
        await repo.complete(owner,row.id,result(request))
        changed=result(request);changed.summary='changed'
        with pytest.raises(DiagnosisConflictError):await repo.complete(owner,row.id,changed)
        with pytest.raises(DiagnosisConflictError):await repo.start(owner,row.id)
    run(action)


@pytest.mark.parametrize('kind',['oversized','duplicates','unavailable_cause','nonfinite','too_many'])
def test_invalid_evidence_never_writes_terminal_state(kind):
    async def action(db,repo,owner,other,request):
        row=await repo.create(owner,request);await repo.start(owner,row.id)
        data=result(request)
        if kind=='oversized':data.evidence[0].output={'large':'x'*17000}
        elif kind=='duplicates':data.evidence.append(data.evidence[0].model_copy(deep=True))
        elif kind=='unavailable_cause':data.evidence[0].result=DiagnosticTestResult(status='unavailable',detail='missing binary')
        elif kind=='nonfinite':data.evidence[0].result.measurements[0].value=float('nan')
        else:
            data.evidence=[data.evidence[0].model_copy(update={'id':f'e{i}'},deep=True) for i in range(14)]
            data.cause_evidence_ids=['e1']
        with pytest.raises((ValueError,DiagnosisConflictError)):await repo.complete(owner,row.id,data)
        assert (await repo.get(owner,row.id)).status=='running'
        assert await db.scalar(select(func.count()).select_from(EvidenceRow))==0
    run(action)


def test_legacy_rows_are_preserved_and_excluded_from_structured_queries():
    async def action(db,repo,owner,other,request):
        legacy=Diagnosis(job_id=request.job_id,cause='Legacy history')
        db.add(legacy);await db.flush()
        db.add(EvidenceRow(diagnosis_id=legacy.id,tool='legacy-tool',command='old command',output='old output'))
        await db.flush()
        assert await repo.get(owner,legacy.id) is None
        assert await repo.list_for_deployment(owner,request.deployment_id)==[]
        row=await repo.create(owner,request)
        assert row.id!=legacy.id and legacy.cause=='Legacy history'
    run(action)


@pytest.mark.parametrize('limit,offset',[(True,0),(0,0),(101,0),(20,-1),(20,True),(20,10001)])
def test_pagination_is_bounded(limit,offset):
    async def action(db,repo,owner,other,request):
        with pytest.raises(ValueError):await repo.list_for_deployment(owner,request.deployment_id,limit=limit,offset=offset)
    run(action)


@pytest.mark.parametrize('change',[dict(schema_version=None),dict(spec_version=2),dict(status='other'),dict(health='healthy')])
def test_database_rejects_bypassed_invalid_context(change):
    async def action(db,repo,owner,other,request):
        values=dict(schema_version='1.0',deployment_id=request.deployment_id,job_id=request.job_id,spec_id=request.spec_id,
            spec_version=1,status='pending',purpose='investigate',include_peer_checks=False,request_snapshot={},cause_evidence_ids=[])
        with pytest.raises(DBAPIError):
            async with db.begin_nested():
                await db.execute(Diagnosis.__table__.insert().values(**(values|change)))
    run(action)


def test_transaction_rollback_does_not_publish_a_diagnosis():
    async def action(db,repo,owner,other,request):
        async with db.begin_nested() as transaction:
            row=await repo.create(owner,request)
            ident=row.id
            await repo.start(owner,ident);await repo.complete(owner,ident,result(request))
            await transaction.rollback()
        assert await repo.get(owner,ident) is None
        assert await db.scalar(select(func.count()).select_from(EvidenceRow))==0
    run(action)


def test_concurrent_retries_and_completion_are_serialized():
    from sqlalchemy import delete
    async def scenario():
        engine=create_async_engine(URL,poolclass=NullPool)
        context=None
        try:
            async with AsyncSession(engine,expire_on_commit=False) as setup:
                owner,other,request=await seed(setup)
                row=await SQLAlchemyDiagnosisRepository(setup).create(owner,request)
                await setup.commit()
                context=(owner,other,request,row.id)
            async with AsyncSession(engine,expire_on_commit=False) as a, AsyncSession(engine,expire_on_commit=False) as b:
                first,second=SQLAlchemyDiagnosisRepository(a),SQLAlchemyDiagnosisRepository(b)
                assert (await first.create(owner,request)).id==row.id
                with pytest.raises(DBAPIError) as error:await second.create(owner,request)
                assert error.value.orig.sqlstate=='55P03'
                await b.rollback();await a.commit()
                assert (await second.create(owner,request)).id==row.id
                await second.start(owner,row.id);await b.commit()
                await first.complete(owner,row.id,result(request))
                with pytest.raises(DBAPIError) as error:await second.fail(owner,row.id,'timeout')
                assert error.value.orig.sqlstate=='55P03'
                await b.rollback();await a.commit()
                assert (await second.complete(owner,row.id,result(request))).status=='succeeded'
                assert await b.scalar(select(func.count()).select_from(EvidenceRow).where(EvidenceRow.diagnosis_id==row.id))==1
        finally:
            if context:
                owner,other,request,ident=context
                async with engine.begin() as conn:
                    await conn.execute(delete(EvidenceRow).where(EvidenceRow.diagnosis_id==ident))
                    await conn.execute(delete(Diagnosis).where(Diagnosis.id==ident))
                    await conn.execute(delete(Deployment).where(Deployment.id==request.deployment_id))
                    await conn.execute(delete(NetworkSpecVersion).where(NetworkSpecVersion.spec_id==request.spec_id))
                    await conn.execute(delete(NetworkSpecModel).where(NetworkSpecModel.id==request.spec_id))
                    await conn.execute(delete(Job).where(Job.id==request.job_id))
                    await conn.execute(delete(User).where(User.id.in_((owner,other))))
            await engine.dispose()
    asyncio.run(scenario())


@pytest.mark.parametrize('which',['key','position','payload','raw_command','null_id','null_tool'])
def test_evidence_database_constraints(which):
    async def action(db,repo,owner,other,request):
        row=await repo.create(owner,request);await repo.start(owner,row.id)
        await repo.record_evidence(owner,row.id,evidence())
        data=dict(diagnosis_id=row.id,tool='ping',evidence_key='e2',position=1,payload=dict(id='e2',tool='ping'))
        if which=='key':data.update(evidence_key='e1',payload=dict(id='e1',tool='ping'))
        elif which=='position':data['position']=0
        elif which=='payload':data['payload']={'id':'wrong','tool':'ping'}
        elif which=='null_id':data['payload']['id']=None
        elif which=='null_tool':data['payload']['tool']=None
        else:data['command']='arbitrary shell'
        with pytest.raises(DBAPIError):
            async with db.begin_nested():await db.execute(EvidenceRow.__table__.insert().values(**data))
    run(action)


def test_documentary_sources_roundtrip_without_becoming_live_evidence():
    async def action(db,repo,owner,other,request):
        from shared.models.diagnosis import KnowledgeReference
        row=await repo.create(owner,request)
        await repo.start(owner,row.id)
        value=result(request)
        value.knowledge_sources=[KnowledgeReference(id='doc-1',source='technical-guide',content='Documentary hypothesis')]
        value.knowledge_reference_ids=['doc-1']
        saved=await repo.complete(owner,row.id,value)
        loaded=await repo.get(owner,row.id)
        assert loaded.result.knowledge_sources==saved.result.knowledge_sources
        assert loaded.result.knowledge_reference_ids==['doc-1']
        assert loaded.result.cause_evidence_ids==['e1']
        assert await repo.get(other,row.id) is None
    run(action)
