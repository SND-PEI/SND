"""Testes automatizados da Etapa 1 do módulo RAG (chunker, embedder e retriever)."""

import pytest

from worker.rag.chunker import chunk_markdown, load_knowledge_chunks
from worker.rag.embedder import ItEmbedder, TfidfEmbedder, cosine_similarity
from worker.rag.retriever import KnowledgeIndex


@pytest.fixture(scope="module")
def index() -> KnowledgeIndex:
    """Carrega a base de conhecimento uma única vez para todos os testes deste ficheiro."""
    return KnowledgeIndex.from_knowledge_dir()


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
        "snd_network_spec_v2_rules.md",
        "testbed_operations_and_troubleshooting.md",
        "ueransim_ran_ue.md",
    }
    assert len(chunks) == 17
    assert all(chunk.content.strip() for chunk in chunks)
    # Garante que não há "batota" (nenhum chunk tem o JSON do s1-basic pré-feito)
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


def test_retrieve_network_request_combines_slicing_dnn_and_ran_docs(index: KnowledgeIndex):
    """Verifica que um pedido de rede recupera as várias peças técnicas (Slicing, DNN/NAT, gNB/UE)."""
    results = index.retrieve(
        "Create a 5G SA network with 1 UE, 1 gNB, eMBB slice and internet DNN with NAT",
        top_k=5,
    )

    returned_ids = {item.chunk.id for item in results}
    # Tem de ir buscar as peças individuais aos vários documentos técnicos:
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
    assert "snd_network_spec_v2_rules.md#1" in returned_ids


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

