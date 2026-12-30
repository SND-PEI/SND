"""Indexes the knowledge base chunks and finds the most relevant ones for a question."""

from dataclasses import dataclass
from pathlib import Path

from worker.rag.chunker import DEFAULT_KNOWLEDGE_DIR, Chunk, load_knowledge_chunks
from worker.rag.embedder import (
    Embedder,
    cosine_similarity,
    create_default_embedder,
    get_embedder_id,
)
from worker.rag.store import (
    DEFAULT_INDEX_PATH,
    compute_knowledge_hash,
    load_stored_index,
    save_stored_index,
)


@dataclass(frozen=True)
class ScoredChunk:
    """A Chunk with its similarity score (between -1.0 and 1.0)."""

    chunk: Chunk
    score: float


class KnowledgeIndex:
    """Holds the chunks and their vectors and answers searches (retrieval)."""

    def __init__(
        self,
        chunks: list[Chunk],
        embedder: Embedder,
        vectors: list[list[float]] | None = None,
        content_hash: str = "",
    ) -> None:
        self.chunks = chunks
        self.embedder = embedder
        self.content_hash = content_hash
        # Vectors already loaded from disk are reused;
        # otherwise the embeddings of all the chunks are computed now.
        self.vectors: list[list[float]] = (
            vectors
            if vectors is not None
            else (self.embedder.embed([chunk.content for chunk in chunks]) if chunks else [])
        )

    @classmethod
    def from_knowledge_dir(
        cls,
        knowledge_dir: Path = DEFAULT_KNOWLEDGE_DIR,
        embedder: Embedder | None = None,
        index_path: Path | None = DEFAULT_INDEX_PATH,
    ) -> "KnowledgeIndex":
        """Loads the index from disk if the .md files and the model didn't change, or indexes again."""
        expected_embedder_id = get_embedder_id(embedder)
        current_hash = compute_knowledge_hash(knowledge_dir, embedder_id=expected_embedder_id)

        # 1. Try the index saved on disk, if the hash of the .md files + embedder is the same
        if index_path is not None:
            stored = load_stored_index(index_path)
            if stored is not None and stored.content_hash == current_hash:
                active_embedder = embedder or create_default_embedder(
                    [c.content for c in stored.chunks]
                )
                return cls(
                    chunks=stored.chunks,
                    embedder=active_embedder,
                    vectors=stored.vectors,
                    content_hash=current_hash,
                )

        # 2. No cache, or some .md file / the embedder changed: chunk, embed and save
        chunks = load_knowledge_chunks(knowledge_dir)
        active_embedder = embedder or create_default_embedder([c.content for c in chunks])
        index = cls(chunks=chunks, embedder=active_embedder, content_hash=current_hash)

        # The model actually used to build the index.
        final_hash = compute_knowledge_hash(
            knowledge_dir, embedder_id=get_embedder_id(active_embedder)
        )
        index.content_hash = final_hash

        if index_path is not None:
            save_stored_index(index_path, final_hash, index.chunks, index.vectors)

        return index

    def retrieve(self, query: str, top_k: int = 6) -> list[ScoredChunk]:
        """Returns the 'top_k' most relevant chunks for the question 'query'."""
        if not query.strip() or not self.chunks or top_k <= 0:
            return []

        # 1. Turn the user's/Planner's question into a vector with the SAME embedder
        query_vector = self.embedder.embed([query])[0]
        if any(len(vector) != len(query_vector) for vector in self.vectors):
            raise ValueError("Embedding dimensions changed; rebuild the index.")

        # 2. Cosine similarity between the question and each indexed chunk
        scored: list[ScoredChunk] = [
            ScoredChunk(chunk=chunk, score=cosine_similarity(query_vector, chunk_vec))
            for chunk, chunk_vec in zip(self.chunks, self.vectors)
        ]

        # 3. Sort from highest to lowest score and return only the top_k best
        scored.sort(key=lambda item: item.score, reverse=True)
        return scored[:top_k]

    @staticmethod
    def format_context(results: list[ScoredChunk]) -> str:
        """Formats the retrieved chunks as one block of text for the Planner prompt."""
        blocks = [
            f"[Fonte: {item.chunk.id} | score={item.score:.3f}]\n{item.chunk.content}"
            for item in results
        ]
        return "\n\n---\n\n".join(blocks)


if __name__ == "__main__":
    # Try the whole RAG in the terminal with: python -m worker.rag.retriever
    index = KnowledgeIndex.from_knowledge_dir()

    sample_queries = [
        "Create a 5G SA network with 1 UE, 1 gNB, eMBB slice and internet DNN with NAT",
        "What TAC values are valid or reserved in Open5GS AMF and NetworkSpec v2.0?",
        "Why does UE ping fail on a single VM and how does useNamespace fix it?",
    ]

    for query in sample_queries:
        print("=" * 80)
        print(f"PERGUNTA: {query}\n")
        top_results = index.retrieve(query, top_k=6)
        for rank, res in enumerate(top_results, start=1):
            print(
                f"  #{rank} (score={res.score:.3f}) [{res.chunk.id}] "
                f"{res.chunk.section_title}"
            )
        print()
