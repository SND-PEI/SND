"""Testes automatizados do módulo RAG (chunker, embedder, store, pgvector e retriever)."""

import io
import json
from pathlib import Path
from typing import Any

import pytest

from worker.rag.chunker import chunk_markdown, load_knowledge_chunks
from worker.rag.embedder import (
    ItEmbedder,
    TfidfEmbedder,
    cosine_similarity,
    create_default_embedder,
)
from worker.rag.pgvector_store import PgVectorIndex, format_pgvector
from worker.rag.retriever import KnowledgeIndex
from worker.rag.store import compute_knowledge_hash


class CountingEmbedder:
    """Embedder de teste que conta quantas vezes o método embed() foi chamado."""

    def __init__(self) -> None:
        self.calls: int = 0

    def embed(self, texts: list[str]) -> list[list[float]]:
        self.calls += 1
        return [[1.0, float(len(text))] for text in texts]


class FakePgCursor:
    """Simula um cursor PostgreSQL + pgvector em memória para testar o PgVectorIndex sem BD externa."""

    def __init__(self, conn: "FakePgConnection") -> None:
        self.conn = conn
        self._last_rows: list[tuple[Any, ...]] = []

    def __enter__(self) -> "FakePgCursor":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        return None

    @staticmethod
    def _parse_vector(literal: str) -> list[float]:
        return [float(x) for x in literal.strip("[]").split(",") if x]

    def execute(self, query: str, params: tuple[Any, ...] | None = None) -> None:
        sql = " ".join(query.split())
        self.conn.executed_queries.append(sql)

        if sql.startswith("CREATE EXTENSION"):
            self.conn.schema_initialized = True
        elif sql.startswith("SELECT content_hash FROM rag_index_state"):
            self._last_rows = (
                [(self.conn.content_hash,)] if self.conn.content_hash is not None else []
            )
        elif sql.startswith("DELETE FROM rag_chunks"):
            self.conn.chunks.clear()
        elif sql.startswith("INSERT INTO rag_chunks"):
            assert params is not None
            chunk_id, source, doc_title, sec_title, content, vec_literal = params
            self.conn.chunks.append(
                (chunk_id, source, doc_title, sec_title, content, self._parse_vector(vec_literal))
            )
        elif sql.startswith("INSERT INTO rag_index_state"):
            assert params is not None
            self.conn.content_hash = str(params[0])
        elif "<=> %s::vector" in sql:
            assert params is not None
            query_vec = self._parse_vector(params[0])
            top_k = int(params[2])
            scored = [
                (row[0], row[1], row[2], row[3], row[4], cosine_similarity(query_vec, row[5]))
                for row in self.conn.chunks
            ]
            scored.sort(key=lambda item: item[5], reverse=True)
            self._last_rows = scored[:top_k]

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._last_rows[0] if self._last_rows else None

    def fetchall(self) -> list[tuple[Any, ...]]:
        return list(self._last_rows)


class FakePgConnection:
    """Simula uma ligação PostgreSQL para validar as queries SQL do PgVectorIndex."""

    def __init__(self) -> None:
        self.schema_initialized: bool = False
        self.content_hash: str | None = None
        self.chunks: list[tuple[str, str, str, str, str, list[float]]] = []
        self.commits: int = 0
        self.executed_queries: list[str] = []

    def cursor(self) -> FakePgCursor:
        return FakePgCursor(self)

    def commit(self) -> None:
        self.commits += 1


@pytest.fixture(scope="module")
def index(tmp_path_factory: pytest.TempPathFactory) -> KnowledgeIndex:
    """Carrega a base de conhecimento uma única vez usando um ficheiro de índice temporário."""
    index_file = tmp_path_factory.mktemp("rag_index") / "index.json"
    chunks = load_knowledge_chunks()
    return KnowledgeIndex.from_knowledge_dir(index_path=index_file, embedder=TfidfEmbedder([c.content for c in chunks]))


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


def test_knowledge_base_loads_all_reference_documents():
    """Garante que os 4 ficheiros .md de referência são carregados sem conter cenários pré-feitos."""
    chunks = load_knowledge_chunks()
    sources = {chunk.source for chunk in chunks}

    assert sources == {
        "open5gs_5g_sa_core.md",
        "snd_network_spec_v3_rules.md",
        "testbed_operations_and_troubleshooting.md",
        "ueransim_ran_ue.md",
        "snd_diagnosis_observations.md",
        "snd_diagnosis_core_sessions.md",
        "snd_diagnosis_connectivity.md",
        "snd_diagnosis_throughput.md",
    }
    assert len(chunks) > 17
    assert all(chunk.content.strip() for chunk in chunks)
    assert all("s1-basic" not in chunk.content for chunk in chunks)


def test_tfidf_embedder_produces_normalized_vectors():
    """Verifica que os vetores gerados têm norma 1.0 (similaridade consigo próprio = 1.0)."""
    embedder = TfidfEmbedder(["Open5GS AMF TAC", "UERANSIM gNB and UE simulation"])
    vectors = embedder.embed(["Open5GS AMF TAC"])

    assert len(vectors) == 1
    assert cosine_similarity(vectors[0], vectors[0]) == pytest.approx(1.0)


def test_it_embedder_requires_configured_url(monkeypatch):
    """Garante que o ItEmbedder dá um erro claro se o URL do modelo do IT não estiver definido."""
    monkeypatch.delenv("IT_EMBEDDING_URL", raising=False)
    embedder = ItEmbedder()

    with pytest.raises(ValueError, match="IT_EMBEDDING_URL"):
        embedder.embed(["test query"])


def test_create_default_embedder_uses_it_model_when_configured(monkeypatch):
    """Verifica seleção explícita do modelo IT e erro quando falta configuração."""
    monkeypatch.setenv("IT_EMBEDDING_URL", "http://it-server.internal/embed")
    monkeypatch.setenv("IT_EMBEDDING_MODEL", "test-model")
    embedder = create_default_embedder(["sample text"])
    assert isinstance(embedder, ItEmbedder)
    assert embedder.model == "test-model"

    monkeypatch.delenv("IT_EMBEDDING_URL", raising=False)
    with pytest.raises(ValueError, match="IT_EMBEDDING_URL"):
        create_default_embedder(["sample text"])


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


def test_retrieve_network_request_combines_slicing_dnn_and_ran_docs(index: KnowledgeIndex):
    """Verifica que um pedido de rede recupera as várias peças técnicas (Slicing, DNN/NAT, gNB/UE)."""
    results = index.retrieve(
        "Create a 5G SA network with 1 UE, 1 gNB, eMBB slice and internet DNN with NAT",
        top_k=5,
    )

    returned_ids = {item.chunk.id for item in results}
    assert "open5gs_5g_sa_core.md#2" in returned_ids  # Slicing (eMBB -> sst: 1)
    assert "open5gs_5g_sa_core.md#3" in returned_ids  # DNN internet + NAT
    assert "ueransim_ran_ue.md#1" in returned_ids     # gNB configuration


def test_retrieve_tac_rules_returns_amf_and_contract_sections(index: KnowledgeIndex):
    """Pergunta sobre valores válidos/reservados de TAC e verifica que devolve PLMN/TAC e regras v2.0."""
    results = index.retrieve(
        "What TAC values are valid or reserved in Open5GS AMF and NetworkSpec v2.0?",
        top_k=3,
    )

    returned_ids = {item.chunk.id for item in results}
    assert "open5gs_5g_sa_core.md#1" in returned_ids
    assert "snd_network_spec_v3_rules.md#1" in returned_ids


def test_retrieve_single_vm_ping_issue_returns_troubleshooting_and_namespace(index: KnowledgeIndex):
    """Pergunta sobre falha de ping na mesma VM e verifica que devolve troubleshooting e useNamespace."""
    results = index.retrieve(
        "Why does UE ping fail on a single VM and how does useNamespace fix it?",
        top_k=2,
    )

    returned_ids = {item.chunk.id for item in results}
    assert "testbed_operations_and_troubleshooting.md#3" in returned_ids
    assert "ueransim_ran_ue.md#3" in returned_ids


def test_format_context_includes_source_and_content(index: KnowledgeIndex):
    """Verifica que o contexto formatado para o Planner inclui a fonte, o score e o texto."""
    results = index.retrieve("Open5GS TAC reserved", top_k=1)
    context_text = index.format_context(results)

    assert "[Fonte: open5gs_5g_sa_core.md#1 | score=" in context_text
    assert "0xFFFFFE" in context_text


def test_index_persists_to_disk_and_reloads_without_recomputing(tmp_path: Path):
    """Garante que na 2.ª chamada os vetores são lidos do disco sem chamar embed() de novo."""
    docs_dir = tmp_path / "knowledge"
    docs_dir.mkdir()
    (docs_dir / "doc.md").write_text("# Doc\n## Section A\nOpen5GS AMF configuration\n", encoding="utf-8")
    index_path = tmp_path / "index.json"

    embedder = CountingEmbedder()

    first_index = KnowledgeIndex.from_knowledge_dir(
        knowledge_dir=docs_dir, embedder=embedder, index_path=index_path
    )
    assert embedder.calls == 1
    assert index_path.is_file()

    second_index = KnowledgeIndex.from_knowledge_dir(
        knowledge_dir=docs_dir, embedder=embedder, index_path=index_path
    )
    assert embedder.calls == 1
    assert second_index.chunks == first_index.chunks
    assert second_index.vectors == first_index.vectors


def test_index_auto_updates_when_knowledge_file_changes(tmp_path: Path):
    """Garante que se um ficheiro .md for editado ou adicionado, o índice é recalculado automaticamente."""
    docs_dir = tmp_path / "knowledge"
    docs_dir.mkdir()
    doc_file = docs_dir / "doc.md"
    doc_file.write_text("# Doc\n## Section 1\nInitial content\n", encoding="utf-8")
    index_path = tmp_path / "index.json"

    embedder = CountingEmbedder()
    first_index = KnowledgeIndex.from_knowledge_dir(
        knowledge_dir=docs_dir, embedder=embedder, index_path=index_path
    )
    hash_before = compute_knowledge_hash(docs_dir)
    assert len(first_index.chunks) == 1
    assert embedder.calls == 1

    doc_file.write_text(
        "# Doc\n## Section 1\nInitial content\n\n## Section 2\nUpdated URLLC slice rules\n",
        encoding="utf-8",
    )
    hash_after = compute_knowledge_hash(docs_dir)
    assert hash_after != hash_before

    updated_index = KnowledgeIndex.from_knowledge_dir(
        knowledge_dir=docs_dir, embedder=embedder, index_path=index_path
    )
    assert embedder.calls == 2
    assert len(updated_index.chunks) == 2
    assert updated_index.chunks[1].section_title == "Section 2"


def test_pgvector_index_syncs_and_retrieves_chunks(tmp_path: Path):
    """Valida que o PgVectorIndex cria o schema, sincroniza por hash e pesquisa com '<=>'."""
    docs_dir = tmp_path / "knowledge"
    docs_dir.mkdir()
    doc_file = docs_dir / "open5gs.md"
    doc_file.write_text(
        "# Open5GS\n"
        "## TAC Rules\n"
        "TAC 0xFFFFFE is reserved in 3GPP.\n\n"
        "## Slicing Rules\n"
        "Use SST 1 for eMBB slices.\n",
        encoding="utf-8",
    )

    chunks = load_knowledge_chunks(docs_dir)
    embedder = TfidfEmbedder([c.content for c in chunks])
    conn = FakePgConnection()
    pg_index = PgVectorIndex(connection=conn, embedder=embedder)

    assert format_pgvector([0.5, -0.25]) == "[0.5,-0.25]"

    # 1.ª sincronização: cria tabelas, insere os 2 chunks e guarda o hash
    reindexed = pg_index.sync_knowledge_dir(docs_dir)
    assert reindexed is True
    assert conn.schema_initialized is True
    assert len(conn.chunks) == 2

    # 2.ª sincronização sem alterações nos .md: não volta a inserir (devolve False)
    reindexed_again = pg_index.sync_knowledge_dir(docs_dir)
    assert reindexed_again is False

    # Pesquisa via SQL (<=>) pelo TAC reservado
    results = pg_index.retrieve("reserved TAC 0xFFFFFE", top_k=1)
    assert len(results) == 1
    assert results[0].chunk.section_title == "TAC Rules"
    assert results[0].score > 0.0


def test_index_auto_updates_when_embedder_model_changes(tmp_path: Path):
    """Garante que mudar o modelo de embedding invalida a cache e recalcula os vetores."""
    docs_dir = tmp_path / "knowledge"
    docs_dir.mkdir()
    (docs_dir / "doc.md").write_text("# Doc\n## Section 1\nOpen5GS slicing\n", encoding="utf-8")
    index_path = tmp_path / "index.json"

    embedder_a = CountingEmbedder()
    embedder_a.model_id = "model-a"  # type: ignore[attr-defined]
    KnowledgeIndex.from_knowledge_dir(
        knowledge_dir=docs_dir, embedder=embedder_a, index_path=index_path
    )
    assert embedder_a.calls == 1

    # Mesmo ficheiro .md, mas modelo de embedding diferente -> deve recalcular
    embedder_b = CountingEmbedder()
    embedder_b.model_id = "model-b"  # type: ignore[attr-defined]
    KnowledgeIndex.from_knowledge_dir(
        knowledge_dir=docs_dir, embedder=embedder_b, index_path=index_path
    )
    assert embedder_b.calls == 1


def test_it_embedder_does_not_fall_back_on_network_error(monkeypatch):
    from urllib import error
    def failing_urlopen(req, timeout=0):
        raise error.URLError("private network details")
    monkeypatch.setattr("worker.rag.embedder.request.urlopen", failing_urlopen)
    embedder = ItEmbedder(endpoint_url="https://example.test/embed", model="test-model")
    with pytest.raises(RuntimeError, match="Embedding service unavailable") as exc:
        embedder.embed(["Open5GS"])
    assert "private" not in str(exc.value)


def test_portuguese_query_retrieves_matching_english_sections(index: KnowledgeIndex):
    """Garante que um pedido em Português funciona mesmo com o TfidfEmbedder offline."""
    results = index.retrieve(
        "Criar uma rede 5G SA numa única máquina virtual com 2 fatias, 1 antena e 5 telemóveis",
        top_k=6,
    )
    returned_ids = {item.chunk.id for item in results}
    assert "open5gs_5g_sa_core.md#2" in returned_ids
    assert "ueransim_ran_ue.md#1" in returned_ids


def test_retrieve_for_agent_returns_query_sections_and_context(index: KnowledgeIndex):
    """Valida a função direta retrieve_for_agent exportada em worker.rag."""
    from worker.rag import retrieve_for_agent

    query = "Create a 5G SA network with 1 gNB and 2 slices"
    payload = retrieve_for_agent(query, top_k=6, index=index)

    assert payload["query"] == query
    assert len(payload["sections"]) == 6
    assert "[Fonte:" in payload["context"]

