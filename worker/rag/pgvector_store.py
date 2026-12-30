"""RAG vector storage and search in PostgreSQL with the pgvector extension."""

from pathlib import Path
from typing import Any, Protocol

from worker.rag.chunker import DEFAULT_KNOWLEDGE_DIR, Chunk, load_knowledge_chunks
from worker.rag.embedder import Embedder, create_default_embedder, get_embedder_id
from worker.rag.retriever import KnowledgeIndex, ScoredChunk
from worker.rag.store import compute_knowledge_hash

# SQL run automatically at startup to make sure the pgvector extension
# and the two RAG tables exist in the PostgreSQL database
SCHEMA_SQL = """
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS rag_index_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    content_hash TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS rag_chunks (
    id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    document_title TEXT NOT NULL,
    section_title TEXT NOT NULL,
    content TEXT NOT NULL,
    embedding vector NOT NULL
);
"""

# SQL query with the '<=>' operator (pgvector cosine distance):
# score = 1 - cosine_distance, ordered from most alike (smallest distance) to least alike
RETRIEVE_SQL = """
SELECT id, source, document_title, section_title, content,
       1 - (embedding <=> %s::vector) AS score
FROM rag_chunks
ORDER BY embedding <=> %s::vector ASC
LIMIT %s;
"""


class DbCursor(Protocol):
    """Minimal protocol of an SQL cursor (compatible with psycopg / PEP 249)."""

    def execute(self, query: str, params: tuple[Any, ...] | None = None) -> Any:
        ...

    def fetchone(self) -> tuple[Any, ...] | None:
        ...

    def fetchall(self) -> list[tuple[Any, ...]]:
        ...

    def __enter__(self) -> "DbCursor":
        ...

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> Any:
        ...


class DbConnection(Protocol):
    """Minimal protocol of a PostgreSQL connection (compatible with psycopg / PEP 249)."""

    def cursor(self) -> DbCursor:
        ...

    def commit(self) -> None:
        ...


def format_pgvector(vector: list[float]) -> str:
    """Turns a list of Python floats into the text format of the pgvector 'vector' type.

    Example: [0.25, -0.5, 1.0] -> "[0.25,-0.5,1.0]"
    """
    return "[" + ",".join(f"{val:.8g}" for val in vector) + "]"


class PgVectorIndex:
    """Indexes and searches the chunks directly in PostgreSQL + pgvector."""

    def __init__(self, connection: DbConnection, embedder: Embedder | None = None) -> None:
        self.connection = connection
        self.embedder = embedder

    def ensure_schema(self) -> None:
        """Creates the 'vector' extension and the RAG tables if they don't exist yet."""
        with self.connection.cursor() as cur:
            cur.execute(SCHEMA_SQL)
        self.connection.commit()

    def sync_knowledge_dir(self, knowledge_dir: Path = DEFAULT_KNOWLEDGE_DIR) -> bool:
        """Syncs the knowledge/ folder with PostgreSQL.

        - If the content_hash (SHA-256 of the .md files + embedder_id) in the DB is the current one,
          computes nothing and returns False.
        - If some .md file or the embedding model changed (or the DB is empty),
          computes the chunks and embeddings again, updates the rag_chunks table and returns True.
        """
        self.ensure_schema()
        expected_embedder_id = get_embedder_id(self.embedder)
        current_hash = compute_knowledge_hash(knowledge_dir, embedder_id=expected_embedder_id)

        with self.connection.cursor() as cur:
            cur.execute("SELECT content_hash FROM rag_index_state WHERE id = 1;")
            row = cur.fetchone()
            if row is not None and row[0] == current_hash:
                return False

        # The .md files or the embedder changed (or this is the first time): load the chunks and embed them
        chunks = load_knowledge_chunks(knowledge_dir)
        if self.embedder is None:
            self.embedder = create_default_embedder([c.content for c in chunks])

        vectors = self.embedder.embed([c.content for c in chunks]) if chunks else []
        final_hash = compute_knowledge_hash(
            knowledge_dir, embedder_id=get_embedder_id(self.embedder)
        )

        with self.connection.cursor() as cur:
            cur.execute("DELETE FROM rag_chunks;")
            for chunk, vec in zip(chunks, vectors):
                cur.execute(
                    """
                    INSERT INTO rag_chunks (id, source, document_title, section_title, content, embedding)
                    VALUES (%s, %s, %s, %s, %s, %s::vector);
                    """,
                    (
                        chunk.id,
                        chunk.source,
                        chunk.document_title,
                        chunk.section_title,
                        chunk.content,
                        format_pgvector(vec),
                    ),
                )
            cur.execute(
                """
                INSERT INTO rag_index_state (id, content_hash)
                VALUES (1, %s)
                ON CONFLICT (id) DO UPDATE SET content_hash = EXCLUDED.content_hash;
                """,
                (final_hash,),
            )
        self.connection.commit()
        return True

    def retrieve(self, query: str, top_k: int = 6) -> list[ScoredChunk]:
        """Turns the question into a vector and searches by cosine distance in pgvector."""
        if not query.strip() or top_k <= 0:
            return []
        if self.embedder is None:
            chunks = load_knowledge_chunks()
            self.embedder = create_default_embedder([c.content for c in chunks])

        query_vec = self.embedder.embed([query])[0]
        vec_literal = format_pgvector(query_vec)

        with self.connection.cursor() as cur:
            cur.execute(RETRIEVE_SQL, (vec_literal, vec_literal, top_k))
            rows = cur.fetchall()

        return [
            ScoredChunk(
                chunk=Chunk(
                    id=str(row[0]),
                    source=str(row[1]),
                    document_title=str(row[2]),
                    section_title=str(row[3]),
                    content=str(row[4]),
                ),
                score=float(row[5]),
            )
            for row in rows
        ]

    @staticmethod
    def format_context(results: list[ScoredChunk]) -> str:
        """Formats the chunks retrieved from PostgreSQL for the Planner prompt."""
        return KnowledgeIndex.format_context(results)
