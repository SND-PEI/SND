from shared.models.plugin import PluginMetadata
from worker.diagnosis.plugins.rag import DiagnosisRagPlugin
from worker.diagnosis.plugins.rag import DiagnosisSearchArguments as SearchArguments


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
