"""Actual agent/registry with controlled retrieval/model; no external calls."""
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
    return DiagnosisRequest(deployment_id=uuid4(), job_id=uuid4(), spec_id=uuid4(), spec_version=1,
        spec=json.loads(Path('shared/examples/scenarios/s1.json').read_text()),
        failure=dict(status='not_working', vms=[dict(role='all', vmid=130, ip='10.0.0.5')]))


@pytest.mark.parametrize('mode', ['success', 'empty', 'unavailable', 'invented', 'provider_failure', 'not_used', 'disabled', 'healthy'])
def test_selective_retrieval_to_final_reference(monkeypatch, mode):
    monkeypatch.setattr(agent_tools, 'get_checks', lambda v: dict(ok=mode == 'healthy', checks=[
        dict(name='pdu_session', passed=mode == 'healthy'),
        dict(name='ue_peer_coverage', target='internet', passed=True)], error_lines=[]))
    monkeypatch.setattr(agent_tools, '_ssh', lambda *a: pytest.fail('Unexpected SSH'))
    searches = []
    class Retrieval:
        def search(self, args):
            searches.append(args.query)
            if mode == 'unavailable':
                raise RuntimeError('private provider details')
            return dict(query=args.query, sections=[] if mode == 'empty' else [
                dict(id='doc1', source='guide', content='Documentary hypothesis; not live evidence')])
    # Supply a controlled delegate without loading an external embedding/index service.
    from worker.diagnosis.plugins.rag import DiagnosisRagPlugin
    original = DiagnosisRagPlugin.__init__
    def initialize(self, *a, **kw):
        original(self, *a, **kw)
        self.delegate = Retrieval()
    monkeypatch.setattr(DiagnosisRagPlugin, '__init__', initialize)
    class Client:
        rounds = 0
        async def complete(self, messages, tools):
            self.rounds += 1
            assert 'initial_knowledge' not in json.loads(messages[1]['content'])
            if mode == 'disabled':
                assert 'rag__search' not in {t['function']['name'] for t in tools}
            if self.rounds == 1 and mode not in ('not_used', 'disabled'):
                assert searches == []
                return AssistantMessage(role='assistant', tool_calls=[dict(id='search1', type='function',
                    function=dict(name='rag__search', arguments=json.dumps(dict(query='PDU session missing'))))])
            if mode == 'provider_failure':
                raise PlannerError('private provider details')
            ids = ['invented'] if mode == 'invented' else ['doc1'] if mode == 'success' else []
            return AssistantMessage(role='assistant', content=json.dumps(dict(outcome='inconclusive',
                summary='Cause not confirmed', knowledge_reference_ids=ids)))
    client = Client()
    result = asyncio.run(DiagnosisAgent(client, allow_rag=mode != 'disabled', max_corrections=0).run(request()))
    assert result.health == ('healthy' if mode == 'healthy' else 'unhealthy')
    assert result.cause is None and all(e.tool != 'rag' for e in result.evidence)
    assert 'private provider details' not in result.model_dump_json()
    if mode == 'success':
        assert result.knowledge_reference_ids == ['doc1']
    if mode == 'invented':
        assert result.knowledge_reference_ids == []
    if mode in ('empty', 'unavailable', 'not_used', 'disabled', 'healthy'):
        assert result.knowledge_sources == []
    if mode in ('not_used', 'disabled', 'healthy'):
        assert searches == []
    if mode == 'healthy':
        assert client.rounds == 0
    if mode == 'provider_failure':
        assert result.knowledge_sources[0].id == 'doc1'
    if mode == 'unavailable':
        assert 'retrieval was unavailable' in result.summary


def test_checks_only_ignores_rag_authorization(monkeypatch):
    from worker.diagnosis.__main__ import execute
    monkeypatch.setattr(agent_tools, 'get_checks', lambda v: dict(ok=True, checks=[
        dict(name='pdu_session', passed=True),
        dict(name='ue_peer_coverage', target='internet', passed=True)], error_lines=[]))
    monkeypatch.setattr('worker.diagnosis.plugins.rag.RagPlugin', lambda *a, **k: pytest.fail('RAG must not initialize'))
    result = asyncio.run(execute(request(), checks_only=True, allow_rag=True))
    assert result['health'] == 'healthy'
