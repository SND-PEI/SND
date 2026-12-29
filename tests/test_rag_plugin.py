import asyncio
import io
import json
from unittest.mock import patch

import pytest

from shared.models.plugin import PluginMetadata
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


def test_model_or_document_change_requires_explicit_rebuild(prepared):
    settings, docs, _ = prepared
    with pytest.raises(RagError, match='outdated'):
        load_index(settings.model_copy(update={'model':'different-model'}), knowledge_dir=docs)
    (docs/'open5gs.md').write_text('# New\n## Changed\nOther text\n')
    with pytest.raises(RagError, match='outdated'):
        load_index(settings, knowledge_dir=docs)


def test_embedding_failure_is_returned_as_registry_error(prepared):
    settings, docs, _ = prepared
    registry = registry_for(load_index(settings, knowledge_dir=docs))
    with patch('worker.rag.embedder.request.urlopen', side_effect=OSError('private-key')):
        with pytest.raises(RegistryError) as error:
            asyncio.run(registry.execute('rag__search', {'query':'slices'}))
    assert 'private-key' not in str(error.value)
