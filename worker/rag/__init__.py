"""RAG module of the Worker: indexes and retrieves 5G technical documentation."""

from typing import Any

from worker.rag.chunker import DEFAULT_KNOWLEDGE_DIR, Chunk, chunk_markdown, load_knowledge_chunks
from worker.rag.embedder import (
    Embedder,
    ItEmbedder,
    TfidfEmbedder,
    cosine_similarity,
    create_default_embedder,
    get_embedder_id,
)
from worker.rag.pgvector_store import PgVectorIndex, format_pgvector
from worker.rag.retriever import KnowledgeIndex, ScoredChunk
from worker.rag.store import (
    DEFAULT_INDEX_PATH,
    StoredIndex,
    compute_knowledge_hash,
    load_stored_index,
    save_stored_index,
)


def retrieve_for_agent(
    query: str,
    top_k: int = 6,
    index: KnowledgeIndex | PgVectorIndex | None = None,
) -> dict[str, Any]:
    """Takes a natural-language request, runs it through the RAG and returns the request + the sections for the Agent."""
    active_index = index if index is not None else KnowledgeIndex.from_knowledge_dir()
    sections = active_index.retrieve(query, top_k=top_k)
    return {
        "query": query,
        "sections": sections,
        "context": active_index.format_context(sections),
    }


__all__ = [
    "Chunk",
    "DEFAULT_INDEX_PATH",
    "DEFAULT_KNOWLEDGE_DIR",
    "Embedder",
    "ItEmbedder",
    "KnowledgeIndex",
    "PgVectorIndex",
    "ScoredChunk",
    "StoredIndex",
    "TfidfEmbedder",
    "chunk_markdown",
    "compute_knowledge_hash",
    "cosine_similarity",
    "create_default_embedder",
    "format_pgvector",
    "get_embedder_id",
    "load_knowledge_chunks",
    "load_stored_index",
    "retrieve_for_agent",
    "save_stored_index",
]
