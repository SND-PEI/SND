"""Módulo RAG do Worker para indexação e recuperação de documentação técnica 5G."""

from typing import Any

from worker.rag.chunker import DEFAULT_KNOWLEDGE_DIR, Chunk, chunk_markdown, load_knowledge_chunks
from worker.rag.embedder import Embedder, ItEmbedder, TfidfEmbedder, cosine_similarity
from worker.rag.retriever import KnowledgeIndex, ScoredChunk


def retrieve_for_agent(
    query: str,
    top_k: int = 6,
    index: KnowledgeIndex | None = None,
) -> dict[str, Any]:
    """Recebe o pedido em linguagem natural, passa pelo RAG e devolve o pedido + as secções para o Agente."""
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
