"""Indexa os chunks da base de conhecimento e pesquisa os mais relevantes para uma pergunta."""

from dataclasses import dataclass
from pathlib import Path

from worker.rag.chunker import DEFAULT_KNOWLEDGE_DIR, Chunk, load_knowledge_chunks
from worker.rag.embedder import Embedder, TfidfEmbedder, cosine_similarity


@dataclass(frozen=True)
class ScoredChunk:
    """Associa um Chunk à sua pontuação de similaridade (score entre -1.0 e 1.0)."""

    chunk: Chunk
    score: float


class KnowledgeIndex:
    """Guarda os chunks e os seus vetores em memória e responde a pesquisas (retrieval)."""

    def __init__(self, chunks: list[Chunk], embedder: Embedder) -> None:
        self.chunks = chunks
        self.embedder = embedder
        # Gera os vetores de todos os chunks de uma só vez no momento da indexação
        self.vectors: list[list[float]] = (
            self.embedder.embed([chunk.content for chunk in chunks]) if chunks else []
        )

    @classmethod
    def from_knowledge_dir(
        cls,
        knowledge_dir: Path = DEFAULT_KNOWLEDGE_DIR,
        embedder: Embedder | None = None,
    ) -> "KnowledgeIndex":
        """Carrega os .md da pasta knowledge/ e constrói o índice automaticamente.

        Se não for passado um 'embedder' (ex: ItEmbedder), usa o TfidfEmbedder local.
        """
        chunks = load_knowledge_chunks(knowledge_dir)
        active_embedder = embedder or TfidfEmbedder([c.content for c in chunks])
        return cls(chunks=chunks, embedder=active_embedder)

    def retrieve(self, query: str, top_k: int = 3) -> list[ScoredChunk]:
        """Devolve os 'top_k' chunks mais relevantes para a pergunta 'query'."""
        if not query.strip() or not self.chunks or top_k <= 0:
            return []

        # 1. Transforma a pergunta do utilizador/Planner num vetor usando o MESMO embedder
        query_vector = self.embedder.embed([query])[0]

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
        top_results = index.retrieve(query, top_k=4)
        for rank, res in enumerate(top_results, start=1):
            print(
                f"  #{rank} (score={res.score:.3f}) [{res.chunk.id}] "
                f"{res.chunk.section_title}"
            )
        print()
