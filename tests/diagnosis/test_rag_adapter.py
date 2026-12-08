from shared.models.plugin import PluginMetadata
from worker.diagnosis.plugins.rag import DiagnosisRagPlugin
from worker.planner.plugins.rag import SearchArguments


def plugin():
    return DiagnosisRagPlugin(PluginMetadata(plugin_id='rag',name='RAG',description='Knowledge',version='1.0.0',enabled=True))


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
