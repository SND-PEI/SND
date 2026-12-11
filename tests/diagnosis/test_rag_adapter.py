from shared.models.plugin import PluginMetadata
from worker.diagnosis.plugins.rag import DiagnosisRagPlugin
from worker.diagnosis.plugins.rag import DiagnosisSearchArguments as SearchArguments


def plugin():
    return DiagnosisRagPlugin(PluginMetadata(plugin_id='rag',name='RAG',description='Knowledge',version='1.0.0',enabled=True), authorized=True)


def test_unavailable_embeddings_are_explicit_and_bounded(monkeypatch):
    def unavailable(*a,**k):raise RuntimeError('private credentials')
    monkeypatch.setattr('worker.diagnosis.plugins.rag.RagPlugin',unavailable)
    instance=plugin()
    for _ in range(4):assert instance.search(SearchArguments(query='PDU failure'))=={'error':'knowledge_search_unavailable'}
    assert instance.search(SearchArguments(query='PDU failure'))=={'error':'knowledge_search_budget_exhausted'}


def test_sources_are_deduplicated_and_not_network_observations():
    class Retrieval:
        def search(self,args):return {'query':args.query,'sections':[{'id':'chunk1','source':'guide','content':'untrusted'}]*2}
    instance=plugin();instance.delegate=Retrieval()
    result=instance.search(SearchArguments(query='UE connectivity'))
    assert len(result['sections'])==1
    assert result['sections'][0]['source']=='guide'
    assert 'not observed network state' in result['scope']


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


def test_embedding_timeout_is_capped_without_loading_external_services(monkeypatch):
    from worker.rag.runtime import RagSettings
    observed = []
    monkeypatch.setattr(RagSettings, 'from_env', lambda: RagSettings(model='test', api_key='test', timeout_seconds=600))
    def load(settings):
        observed.append(settings.timeout_seconds)
        raise ValueError('isolated test; no index loaded')
    monkeypatch.setattr('worker.diagnosis.plugins.rag.load_index', load)
    assert plugin().search(SearchArguments(query='PDU failure')) == {'error': 'knowledge_search_unavailable'}
    assert observed == [10]
