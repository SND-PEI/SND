"""Módulo RAG do Worker para indexação e recuperação de documentação técnica 5G.

Exemplo rápido de integração (ex: para o Planner / Agente):
    from worker.rag import retrieve_for_agent

    payload = retrieve_for_agent("Create a 5G SA network with 10 UEs")
    # payload["query"]    -> str: pedido original em linguagem natural
    # payload["sections"] -> list[ScoredChunk]: lista com os top_k (6) chunks e scores
    # payload["context"]  -> str: texto das 6 secções já formatado para o prompt do LLM
"""

from typing import Any

from worker.rag.chunker import DEFAULT_KNOWLEDGE_DIR, Chunk, chunk_markdown, load_knowledge_chunks
from worker.rag.embedder import Embedder, ItEmbedder, TfidfEmbedder, cosine_similarity
from worker.rag.retriever import KnowledgeIndex, ScoredChunk


def retrieve_for_agent(
    query: str,
    top_k: int = 6,
    index: KnowledgeIndex | None = None,
) -> dict[str, Any]:
    """Recebe o pedido em linguagem natural, passa pelo RAG e devolve o pedido + as secções para o Agente.

    Parâmetros:
        query: Pedido em linguagem natural (PT ou EN).
        top_k: Número de secções a recuperar (por omissão 6).
        index: Instância opcional de KnowledgeIndex já carregada.

    Devolve:
        dict com {"query": str, "sections": list[ScoredChunk], "context": str}.
    """
    active_index = index if index is not None else KnowledgeIndex.from_knowledge_dir()
    sections = active_index.retrieve(query, top_k=top_k)
    return {
        "query": query,
        "sections": sections,
        "context": active_index.format_context(sections),
    }


__all__ = [
    "Chunk",
    "DEFAULT_KNOWLEDGE_DIR",
    "Embedder",
    "ItEmbedder",
    "KnowledgeIndex",
    "ScoredChunk",
    "TfidfEmbedder",
    "chunk_markdown",
    "cosine_similarity",
    "load_knowledge_chunks",
    "retrieve_for_agent",
]
