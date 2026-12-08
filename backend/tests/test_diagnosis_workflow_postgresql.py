"""Queue lifecycle against PostgreSQL; model execution is explicitly simulated."""
import asyncio
import os
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker
from backend.tests.test_diagnosis_persistence_postgresql import run
from app.diagnosis_worker import run_next
from app.models.deployment import Deployment
from app.models.job import Job
from shared.models.diagnosis import DiagnosisResult

pytestmark=pytest.mark.skipif(not os.environ.get('TEST_DATABASE_URL'),reason='TEST_DATABASE_URL is not set')


@pytest.mark.parametrize('mode',['success','changed_inventory','model_failure','cancelled'])
def test_queue_terminal_paths_preserve_database_state(monkeypatch,mode):
    monkeypatch.setenv('SKYNET_API_KEY','simulated-key')
    calls=[]
    class Agent:
        def __init__(self,*a,**kw):self.progress=kw['on_evidence']
        async def run(self,request):
            calls.append(request)
            if mode=='model_failure':raise RuntimeError('private provider details')
            await self.progress([])
            return DiagnosisResult(deployment_id=request.deployment_id,job_id=request.job_id,
                spec_id=request.spec_id,spec_version=request.spec_version,health='unknown',
                outcome='inconclusive',summary='Simulated model response')
    monkeypatch.setattr('app.diagnosis_worker.DiagnosisAgent',Agent)
    async def action(db,repo,owner,other,request):
        deployment=await db.get(Deployment,request.deployment_id)
        deployment.diagnosis_inventory=request.failure.model_dump(mode='json')['vms']
        await db.flush()
        row=await repo.create(owner,request)
        ident=row.id
        if mode=='changed_inventory':
            deployment.diagnosis_inventory=[];await db.flush()
        if mode=='cancelled':await repo.cancel(owner,ident)
        connection=await db.connection()
        factory=async_sessionmaker(bind=connection,expire_on_commit=False,join_transaction_mode='create_savepoint')
        worked=await run_next(factory)
        db.expire_all()
        stored=await repo.get(owner,ident)
        assert stored.status=={'success':'succeeded','changed_inventory':'failed','model_failure':'failed','cancelled':'cancelled'}[mode]
        if mode in ('changed_inventory','cancelled'):assert calls==[]
        if mode=='success':
            assert stored.result.summary=='Simulated model response'
            assert (await db.get(Job,stored.job_id)).status.value=='succeeded'
        if mode=='model_failure':assert stored.error_code=='execution_failed'
        assert worked is (mode!='cancelled')
    run(action)
