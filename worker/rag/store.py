"""Saves and loads the RAG index on disk and detects changes in the Markdown files."""

from dataclasses import asdict, dataclass
import hashlib
import json
import os
import tempfile
from pathlib import Path

from worker.rag.chunker import DEFAULT_KNOWLEDGE_DIR, Chunk

# Default path of the computed index (chunks + vectors + hash)
DEFAULT_INDEX_PATH = Path(__file__).resolve().parent / ".rag_index.json"


@dataclass(frozen=True)
class StoredIndex:
    """The index data saved on disk."""

    content_hash: str
    chunks: list[Chunk]
    vectors: list[list[float]]


def compute_knowledge_hash(
    knowledge_dir: Path = DEFAULT_KNOWLEDGE_DIR,
    embedder_id: str = "",
) -> str:
    """SHA-256 hash of the current .md files and embedding model.

    If any file is added, deleted, renamed or edited, or the embedding model
    changes (e.g. from 'tfidf' to 'it:qwen3-embed'), the hash is different.
    """
    hasher = hashlib.sha256()

    if embedder_id:
        hasher.update(f"embedder:{embedder_id}".encode("utf-8"))
        hasher.update(b"\0")

    for md_path in sorted(knowledge_dir.glob("*.md")):
        # Normalize line breaks (\r\n -> \n) to get the same hash on Windows and Linux
        normalized_text = md_path.read_text(encoding="utf-8").replace("\r\n", "\n")
        hasher.update(md_path.name.encode("utf-8"))
        hasher.update(b"\0")
        hasher.update(normalized_text.encode("utf-8"))
        hasher.update(b"\0")

    return hasher.hexdigest()


def save_stored_index(
    index_path: Path,
    content_hash: str,
    chunks: list[Chunk],
    vectors: list[list[float]],
) -> None:
    """Saves the hash, the chunks and the vectors in a JSON file on disk."""
    payload = {
        "content_hash": content_hash,
        "chunks": [asdict(chunk) for chunk in chunks],
        "vectors": vectors,
    }
    index_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=index_path.parent,
                                         prefix=".rag-", suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(payload, stream, ensure_ascii=False, allow_nan=False)
            stream.write("\n")
        os.replace(temporary, index_path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)



def load_stored_index(index_path: Path) -> StoredIndex | None:
    """Reads the index saved on disk. Returns None if the file doesn't exist or is invalid."""
    if not index_path.is_file():
        return None

    try:
        raw = json.loads(index_path.read_text(encoding="utf-8"))
        content_hash = str(raw["content_hash"])
        chunks = [Chunk(**item) for item in raw["chunks"]]
        vectors = [[float(val) for val in vec] for vec in raw["vectors"]]
        if len(chunks) != len(vectors):
            return None
        return StoredIndex(content_hash=content_hash, chunks=chunks, vectors=vectors)
    except (KeyError, TypeError, ValueError, json.JSONDecodeError):
        return None
