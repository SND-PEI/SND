"""Testes automatizados do módulo RAG (chunker e embedder)."""

import io
import json

import pytest

from worker.rag.chunker import chunk_markdown
from worker.rag.embedder import ItEmbedder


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
