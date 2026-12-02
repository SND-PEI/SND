"""Indexa os chunks da base de conhecimento e pesquisa os mais relevantes para uma pergunta."""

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
    """Associa um Chunk à sua pontuação de similaridade (score entre -1.0 e 1.0)."""

    chunk: Chunk
    score: float


class KnowledgeIndex:
    """Guarda os chunks e os seus vetores e responde a pesquisas (retrieval)."""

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
        # Se os vetores já vierem carregados do disco, reutiliza-os sem recalcular;
        # caso contrário, calcula os embeddings de todos os chunks agora.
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
        """Carrega o índice do disco se os .md e o modelo não mudaram, ou reindexa automaticamente."""
        expected_embedder_id = get_embedder_id(embedder)
        current_hash = compute_knowledge_hash(knowledge_dir, embedder_id=expected_embedder_id)

        # 1. Tenta carregar o índice já guardado em disco se o hash dos .md + embedder for idêntico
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

        # 2. Se não existir cache ou se algum ficheiro .md / embedder mudou: faz chunking + embedding e guarda
        chunks = load_knowledge_chunks(knowledge_dir)
        active_embedder = embedder or create_default_embedder([c.content for c in chunks])
        index = cls(chunks=chunks, embedder=active_embedder, content_hash=current_hash)

        # Identifica o modelo efetivamente usado para construir o índice.
        final_hash = compute_knowledge_hash(
            knowledge_dir, embedder_id=get_embedder_id(active_embedder)
        )
        index.content_hash = final_hash

        if index_path is not None:
            save_stored_index(index_path, final_hash, index.chunks, index.vectors)

        return index

    def retrieve(self, query: str, top_k: int = 6) -> list[ScoredChunk]:
        """Devolve os 'top_k' chunks mais relevantes para a pergunta 'query'."""
        if not query.strip() or not self.chunks or top_k <= 0:
            return []

        # 1. Transforma a pergunta do utilizador/Planner num vetor usando o MESMO embedder
        query_vector = self.embedder.embed([query])[0]
        if any(len(vector) != len(query_vector) for vector in self.vectors):
            raise ValueError("Embedding dimensions changed; rebuild the index.")

        # 2. Calcula a similaridade de cosseno entre a pergunta e cada chunk indexado
        scored: list[ScoredChunk] = [
            ScoredChunk(chunk=chunk, score=cosine_similarity(query_vector, chunk_vec))
            for chunk, chunk_vec in zip(self.chunks, self.vectors)
        ]

        # 3. Ordena do maior score para o menor e devolve apenas os top_k melhores
        scored.sort(key=lambda item: item.score, reverse=True)
        return scored[:top_k]

    @staticmethod
    def format_context(results: list[ScoredChunk]) -> str:
        """Formata os chunks recuperados num bloco de texto pronto a injetar no prompt do Planner."""
        blocks = [
            f"[Fonte: {item.chunk.id} | score={item.score:.3f}]\n{item.chunk.content}"
            for item in results
        ]
        return "\n\n---\n\n".join(blocks)


if __name__ == "__main__":
    # Permite testar o RAG completo no terminal com: python -m worker.rag.retriever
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
