"""Documentation search inside a diagnosis."""
import asyncio
import json
from pathlib import Path
from uuid import uuid4

import pytest

from shared.models.diagnosis import DiagnosisRequest
from shared.models.plugin import PluginMetadata
from worker.deployment import agent_tools
from worker.diagnosis.agent import DiagnosisAgent
from worker.diagnosis.plugins.rag import DiagnosisRagPlugin, DiagnosisSearchArguments as SearchArguments
from worker.planner.client import AssistantMessage, PlannerError
from worker.planner.plugins.rag import RagPlugin
from worker.rag.chunker import load_knowledge_chunks
from worker.rag.embedder import TfidfEmbedder
from worker.rag.retriever import KnowledgeIndex


def plugin():
    return DiagnosisRagPlugin(PluginMetadata(plugin_id='rag',name='RAG',description='Knowledge',version='1.0.0',enabled=True), authorized=True)


def test_rag_metadata_cannot_bypass_authorization():
    instance = plugin()
    instance.authorized = False
    assert instance.get_tools() == []
    assert instance.search(SearchArguments(query='PDU failure')) == {'error': 'knowledge_search_not_authorized'}


def test_queries_are_bounded_and_scrubbed():
    import pytest
    from worker.diagnosis.plugins.rag import DiagnosisSearchArguments
    query = DiagnosisSearchArguments(query='PDU failure for 001010000000001 password=secret-value')
    assert 'secret-value' not in query.query
    assert '001010000000001' not in query.query
    for data in [dict(query='x' * 513), dict(query='copied\nlog'), dict(query='TCP', top_k=4)]:
        with pytest.raises(ValueError):
            DiagnosisSearchArguments(**data)


def test_final_reference_cannot_invent_a_source():
    from uuid import uuid4
    import pytest
    from shared.models.diagnosis import DiagnosisResult
    args=dict(deployment_id=uuid4(),job_id=uuid4(),spec_id=uuid4(),spec_version=1,
              health='unknown',outcome='inconclusive',summary='Insufficient evidence')
    with pytest.raises(ValueError):
        DiagnosisResult(**args,knowledge_reference_ids=['invented'])
    result=DiagnosisResult(**args,knowledge_sources=[dict(id='doc1',source='guide',content='Documentary hypothesis')],knowledge_reference_ids=['doc1'])
    assert result.health=='unknown' and result.evidence==[]


def index():
    chunks = load_knowledge_chunks()
    return KnowledgeIndex(chunks, TfidfEmbedder([c.content for c in chunks]))


def test_planner_excludes_diagnostic_documents_without_embedding_calls():
    current = index()
    metadata = PluginMetadata(plugin_id='rag', name='RAG', description='Knowledge', version='1.0.0', enabled=True)
    planner = RagPlugin(metadata, index=current)
    assert not any(c.source.startswith('snd_diagnosis_') for c in planner._index.chunks)
    diagnosis = RagPlugin(metadata, index=current, include_diagnosis=True)
    assert any(c.source.startswith('snd_diagnosis_') for c in diagnosis._index.chunks)
    assert planner._index.embedder is current.embedder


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
