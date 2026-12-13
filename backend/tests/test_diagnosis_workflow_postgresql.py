"""Shared-job lifecycle on disposable PostgreSQL; agent and SSH are simulated."""
import asyncio
import os
import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import async_sessionmaker
from backend.tests.test_diagnosis_persistence_postgresql import run
from app.diagnosis_worker import run_next
from app.models.deployment import Deployment, Node
from app.models.job import Job
from app.models.user import User
from app.api.diagnosis_results import start_diagnosis, cancel_diagnosis, DiagnosisOptions
from shared.models.diagnosis import DiagnosisResult

pytestmark = pytest.mark.skipif(not os.environ.get('TEST_DATABASE_URL'), reason='TEST_DATABASE_URL is not set')


@pytest.mark.parametrize('mode', ['success', 'changed_inventory', 'model_failure', 'cancelled', 'failed_deployment', 'cancel_at_progress'])
def test_queue_terminal_paths_preserve_database_state(monkeypatch, mode):
    monkeypatch.setenv('SKYNET_API_KEY', 'simulated-key')
    calls = []
    class Agent:
        def __init__(self, *a, **kw):
            self.progress = kw['on_evidence']
        async def run(self, request):
            calls.append(request)
            if mode == 'model_failure':
                raise RuntimeError('private provider details')
            if mode == 'cancel_at_progress':
                async with factory.begin() as session:
                    job = await session.get(Job, request.job_id)
                    job.status = 'failed'
            await self.progress([])
            return DiagnosisResult(deployment_id=request.deployment_id, job_id=request.job_id,
                spec_id=request.spec_id, spec_version=request.spec_version, health='unknown',
                outcome='inconclusive', summary='Simulated model response')
    monkeypatch.setattr('app.diagnosis_worker.DiagnosisAgent', Agent)
    factory = None
    async def action(db, repo, owner, other, request):
        nonlocal factory
        (await db.get(Job, request.job_id)).status = 'succeeded'
        deployment = await db.get(Deployment, request.deployment_id)
        if mode == 'failed_deployment':
            deployment.status = 'failed'
        node = Node(deployment_id=deployment.id, name='test-vm', type='all', vmid=130,
                    address='10.0.0.5', state='running', created_by='snd')
        db.add(node)
        await db.flush()
        user = await db.get(User, owner)
        row = await start_diagnosis(str(deployment.id), DiagnosisOptions(), db, user)
        with pytest.raises(HTTPException) as duplicate:
            await start_diagnosis(str(deployment.id), DiagnosisOptions(), db, user)
        assert duplicate.value.status_code == 409
        if mode == 'changed_inventory':
            node.address = '10.0.0.6'
            await db.flush()
        if mode == 'cancelled':
            await cancel_diagnosis(str(row.id), db, user)
        connection = await db.connection()
        factory = async_sessionmaker(bind=connection, expire_on_commit=False, join_transaction_mode='create_savepoint')
        worked = await run_next(factory)
        db.expire_all()
        stored = await repo.get(owner, row.id)
        success = mode in ('success', 'failed_deployment')
        assert stored.status == ('succeeded' if success else 'failed')
        if mode in ('changed_inventory', 'cancelled'):
            assert calls == []
        if success:
            assert stored.result.summary == 'Simulated model response'
            assert calls[0].purpose == ('investigate' if mode == 'failed_deployment' else 'health_check')
        else:
            assert stored.result is None
            assert stored.error_code == ('cancelled' if mode == 'cancelled' else 'execution_failed')
        assert worked is (mode != 'cancelled')
        # Cancellation at evidence save must terminate one run, not the consumer.
        assert await run_next(factory) is False
    run(action)
