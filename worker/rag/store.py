"""Guarda e carrega o índice do RAG em disco e deteta alterações nos ficheiros Markdown."""

from dataclasses import asdict, dataclass
import hashlib
import json
import os
import tempfile
from pathlib import Path

from worker.rag.chunker import DEFAULT_KNOWLEDGE_DIR, Chunk

# Caminho por omissão onde o índice calculado (chunks + vetores + hash) fica guardado em cache
DEFAULT_INDEX_PATH = Path(__file__).resolve().parent / ".rag_index.json"


@dataclass(frozen=True)
class StoredIndex:
    """Representa os dados do índice guardados em disco."""

    content_hash: str
    chunks: list[Chunk]
    vectors: list[list[float]]


def compute_knowledge_hash(
    knowledge_dir: Path = DEFAULT_KNOWLEDGE_DIR,
    embedder_id: str = "",
) -> str:
    """Calcula um hash SHA-256 único para o estado atual dos .md e do modelo de embedding.

    Se qualquer ficheiro for adicionado, apagado, renomeado, editado, ou se o modelo
    de embedding mudar (ex: de 'tfidf' para 'it:qwen3-embed'), o hash devolvido será diferente.
    """
    hasher = hashlib.sha256()

    if embedder_id:
        hasher.update(f"embedder:{embedder_id}".encode("utf-8"))
        hasher.update(b"\0")

    for md_path in sorted(knowledge_dir.glob("*.md")):
        # Normaliza quebras de linha (\r\n -> \n) para dar o mesmo hash em Windows e Linux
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
    """Guarda o hash, os chunks e os vetores calculados num ficheiro JSON em disco."""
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
    """Lê o índice guardado em disco. Devolve None se o ficheiro não existir ou for inválido."""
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
