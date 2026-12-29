"""Chunks, embeddings, the index and the Planner tool."""
import asyncio
import io
import json
from unittest.mock import Mock, patch

import pytest

from shared.models.plugin import PluginMetadata
from worker.planner.plugins import InMemoryPluginRepository, PluginRegistry, RegistryError
from worker.planner.plugins.rag import RagPlugin
from worker.rag import index as cli
from worker.rag.chunker import chunk_markdown
from worker.rag.embedder import ItEmbedder
from worker.rag.runtime import RagError, RagSettings, build_index, load_index


def test_chunk_markdown_splits_by_h2_and_includes_document_title():
    """Verifica que o chunker divide o Markdown pelas secções '## ' e mantém o título '# '."""
    sample_md = (
        "# Documento de Teste\n\n"
        "Texto introdutório ignorado se estiver fora de secção.\n\n"
        "## Primeira Secção\n"
        "Conteúdo da primeira secção.\n\n"
        "## Segunda Secção\n"
        "Conteúdo da segunda secção.\n"
    )

    chunks = chunk_markdown(sample_md, source="sample.md")

    assert len(chunks) == 2
    assert chunks[0].id == "sample.md#0"
    assert chunks[0].document_title == "Documento de Teste"
    assert chunks[0].section_title == "Primeira Secção"
    assert "# Documento de Teste" in chunks[0].content
    assert "## Primeira Secção" in chunks[0].content
    assert chunks[1].id == "sample.md#1"
    assert chunks[1].section_title == "Segunda Secção"


def test_it_embedder_parses_and_normalizes_http_vectors(monkeypatch):
    """Simula uma resposta HTTP do modelo de embedding do IT ('qwen3-embed') e valida a normalização."""

    class FakeHttpResponse(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.close()

    def fake_urlopen(req, timeout=0):
        body = json.loads(req.data.decode("utf-8"))
        assert body["input"] == ["Open5GS slice"]
        assert body["model"] == "qwen3-embed"
        return FakeHttpResponse(json.dumps({"embeddings": [[3.0, 4.0]]}).encode("utf-8"))

    monkeypatch.setattr("worker.rag.embedder.request.urlopen", fake_urlopen)
    embedder = ItEmbedder(endpoint_url="http://it-server.internal/embed", model="qwen3-embed")
    vectors = embedder.embed(["Open5GS slice"])

    # [3.0, 4.0] normalizado tem norma 5.0 -> [0.6, 0.8]
    assert vectors == [[pytest.approx(0.6), pytest.approx(0.8)]]


def test_it_embedder_does_not_fall_back_on_network_error(monkeypatch):
    from urllib import error
    def failing_urlopen(req, timeout=0):
        raise error.URLError("private network details")
    monkeypatch.setattr("worker.rag.embedder.request.urlopen", failing_urlopen)
    embedder = ItEmbedder(endpoint_url="https://example.test/embed", model="test-model")
    with pytest.raises(RuntimeError, match="Embedding service unavailable") as exc:
        embedder.embed(["Open5GS"])
    assert "private" not in str(exc.value)


@pytest.fixture
def runtime(monkeypatch):
    settings = Mock(name="settings")
    monkeypatch.setattr(cli, "load_dotenv", lambda *a, **k: None)
    monkeypatch.setattr(cli.RagSettings, "from_env", classmethod(lambda cls: settings))
    load, build = Mock(), Mock(return_value=17)
    monkeypatch.setattr(cli, "load_index", load)
    monkeypatch.setattr(cli, "build_index", build)
    return load, build


def test_missing_or_stale_index_is_built(runtime, capsys):
    load, build = runtime
    load.side_effect = RagError("RAG index missing, invalid or outdated; run python -m worker.rag.index.")
    assert cli.main([]) == 0
    build.assert_called_once()
    assert "prepared: 17" in capsys.readouterr().out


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
