import asyncio
import io
import json
from unittest.mock import patch

import httpx
import pytest
from pydantic import ValidationError

from shared.models.plugin import PluginMetadata
from worker.planner.agent import PlannerAgent
from worker.planner.client import SkynetClient, SkynetSettings
from worker.planner.plugins import InMemoryPluginRepository, PluginRegistry, RegistryError
from worker.planner.plugins.rag import RagPlugin
from worker.rag.runtime import RagError, RagSettings, build_index, load_index


def record():
    return PluginMetadata(plugin_id='rag', name='RAG', description='Docs', version='1.0.0', enabled=True)


@pytest.fixture
def prepared(tmp_path):
    docs = tmp_path / 'docs'
    docs.mkdir()
    (docs / 'open5gs.md').write_text('# Open5GS\n## Slicing\nConfigure SST and SD for the slice.\n')
    settings = RagSettings(model='test-model', api_key='fake-key', index_path=tmp_path/'index.json')
    requests = []
    class Response(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *args): self.close()
    def embed(req, timeout=0):
        payload = json.loads(req.data)
        requests.append(payload)
        assert payload['model'] == 'test-model'
        return Response(json.dumps({'data': [{'embedding': [1.0, 0.5]} for _ in payload['input']]}).encode())
    with patch('worker.rag.embedder.request.urlopen', embed):
        assert build_index(settings, knowledge_dir=docs) == 1
        yield settings, docs, requests


def registry_for(index):
    registry = PluginRegistry(InMemoryPluginRepository([record()]),
                              {'rag': lambda metadata: RagPlugin(metadata, index=index)})
    asyncio.run(registry.load())
    return registry


def test_query_via_registry_is_json_and_never_reindexes(prepared):
    settings, docs, requests = prepared
    saved = settings.index_path.read_bytes()
    index = load_index(settings, knowledge_dir=docs)
    assert len(requests) == 1  # Só a preparação chamou o modelo; load é leitura local.
    registry = registry_for(index)
    assert registry.list_tools()[0]['name'] == 'rag__search'
    result = asyncio.run(registry.execute('rag__search', {'query':'Como configurar slices?', 'top_k':1}))
    assert len(requests) == 2
    assert result['sections'][0]['source'] == 'open5gs.md'
    assert 'SST' in result['context']
    json.dumps(result, allow_nan=False)
    assert settings.index_path.read_bytes() == saved


@pytest.mark.parametrize('arguments', [{'query':' '}, {'query':'x','top_k':0}, {'query':'x','top_k':11},
                                     {'query':'x','top_k':'2'}, {'query':'x','index_path':'/tmp/other'}])
def test_bad_arguments_never_call_embedding(prepared, arguments):
    settings, docs, requests = prepared
    registry = registry_for(load_index(settings, knowledge_dir=docs))
    with pytest.raises(ValidationError):
        asyncio.run(registry.execute('rag__search', arguments))
    assert len(requests) == 1


def test_model_or_document_change_requires_explicit_rebuild(prepared):
    settings, docs, _ = prepared
    with pytest.raises(RagError, match='outdated'):
        load_index(settings.model_copy(update={'model':'different-model'}), knowledge_dir=docs)
    (docs/'open5gs.md').write_text('# New\n## Changed\nOther text\n')
    with pytest.raises(RagError, match='outdated'):
        load_index(settings, knowledge_dir=docs)


def test_no_index_is_not_built_by_loading(tmp_path):
    settings = RagSettings(model='test', api_key='fake', index_path=tmp_path/'missing.json')
    with pytest.raises(RagError, match='missing'):
        load_index(settings)
    assert not settings.index_path.exists()


def test_model_missing_does_not_select_tfidf(monkeypatch):
    monkeypatch.delenv('IT_EMBEDDING_MODEL', raising=False)
    with pytest.raises(RagError, match='IT_EMBEDDING_MODEL'):
        RagSettings.from_env()


def test_embedding_failure_is_returned_as_registry_error(prepared):
    settings, docs, _ = prepared
    registry = registry_for(load_index(settings, knowledge_dir=docs))
    with patch('worker.rag.embedder.request.urlopen', side_effect=OSError('private-key')):
        with pytest.raises(RegistryError) as error:
            asyncio.run(registry.execute('rag__search', {'query':'slices'}))
    assert 'private-key' not in str(error.value)


def test_changed_vector_dimension_fails_instead_of_zero_scores(prepared):
    settings, docs, _ = prepared
    index = load_index(settings, knowledge_dir=docs)
    with patch.object(index.embedder, 'embed', return_value=[[1.0, 0.5, 0.2]]):
        with pytest.raises(ValueError, match='dimensions changed'):
            index.retrieve('slices')


def test_agent_calls_rag_and_receives_sources(prepared):
    settings, docs, _ = prepared
    registry = registry_for(load_index(settings, knowledge_dir=docs))
    requests = []
    def chat(request):
        data = json.loads(request.content)
        requests.append(data)
        if len(requests) == 1:
            assert data['tools'][0]['function']['name'] == 'rag__search'
            return httpx.Response(200, json={'choices':[{'finish_reason':'tool_calls', 'message':{
                'role':'assistant', 'tool_calls':[{'id':'rag1', 'type':'function', 'function':{
                    'name':'rag__search','arguments':'{"query":"slices"}'}}]}}]})
        result = json.loads(data['messages'][-1]['content'])
        assert result['ok'] and result['data']['sections'][0]['source'] == 'open5gs.md'
        assert data['messages'][-1]['tool_call_id'] == 'rag1'
        return httpx.Response(200, json={'choices':[{'finish_reason':'stop', 'message':{
            'role':'assistant','content':'Configurar SST e SD (open5gs.md).'}}]})
    agent = PlannerAgent(SkynetClient(SkynetSettings(api_key='fake'), transport=httpx.MockTransport(chat)), registry)
    assert 'open5gs.md' in asyncio.run(agent.run('Como configurar slices?'))
