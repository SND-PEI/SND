"""Actual agent/registry with controlled retrieval and model, no network calls."""
import asyncio
import json
from pathlib import Path
from uuid import uuid4
import pytest
from worker.diagnosis.agent import DiagnosisAgent
from worker.deployment import agent_tools
from shared.models.diagnosis import DiagnosisRequest
from worker.planner.client import AssistantMessage, PlannerError


def request():
    return DiagnosisRequest(deployment_id=uuid4(),job_id=uuid4(),spec_id=uuid4(),spec_version=1,
        spec=json.loads(Path('shared/examples/scenarios/s1.json').read_text()),
        failure=dict(status='not_working',vms=[dict(role='all',vmid=130,ip='10.0.0.5')]))


@pytest.mark.parametrize('mode',['success','empty','unavailable','invented','provider_failure'])
def test_full_retrieval_to_final_reference(monkeypatch,mode):
    monkeypatch.setenv('DIAGNOSIS_RAG_ENABLED','true')
    monkeypatch.setattr(agent_tools,'get_checks',lambda v:dict(ok=False,checks=[dict(name='pdu_session',passed=False)],error_lines=[]))
    monkeypatch.setattr(agent_tools,'_ssh',lambda *a:pytest.fail('Unexpected SSH'))
    class Retrieval:
        def __init__(self,*a):pass
        def search(self,args):
            if mode=='unavailable':raise RuntimeError('private provider details')
            return dict(query=args.query,sections=[] if mode=='empty' else [dict(id='doc1',source='guide',content='Documentary hypothesis; not live evidence')])
    monkeypatch.setattr('worker.diagnosis.plugins.rag.RagPlugin',Retrieval)
    class Client:
        async def complete(self,messages,tools):
            assert 'rag__search' in {t['function']['name'] for t in tools}
            context=json.loads(messages[1]['content'])
            assert 'initial_knowledge' in context
            if mode=='provider_failure':raise PlannerError('private provider details')
            ids=['invented'] if mode=='invented' else ['doc1'] if mode=='success' else []
            return AssistantMessage(role='assistant',content=json.dumps(dict(outcome='inconclusive',summary='Causa não confirmada',knowledge_reference_ids=ids)))
    result=asyncio.run(DiagnosisAgent(Client(),allow_active_probes=True,max_corrections=0).run(request()))
    assert result.health=='unhealthy' and result.cause is None
    assert all(e.tool!='rag' for e in result.evidence)
    assert 'private provider details' not in result.model_dump_json()
    if mode=='success':assert result.knowledge_reference_ids==['doc1']
    if mode=='invented':assert result.knowledge_reference_ids==[]
    if mode in ('empty','unavailable'):assert result.knowledge_sources==[]
    if mode=='provider_failure':assert result.knowledge_sources[0].id=='doc1'
