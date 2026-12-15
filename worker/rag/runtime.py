"""Preparação explícita do índice e carregamento read-only para o Planner."""
import math
import os
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

from .chunker import DEFAULT_KNOWLEDGE_DIR, load_knowledge_chunks
from .embedder import ItEmbedder, get_embedder_id
from .retriever import KnowledgeIndex
from .store import DEFAULT_INDEX_PATH, compute_knowledge_hash, load_stored_index, save_stored_index


class RagError(RuntimeError):
    public_message = True  # messages carry no credentials; safe for logs


class RagSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    url: str = "https://skynet.av.it.pt/api/embeddings"
    model: str = Field(min_length=1)
    api_key: SecretStr
    timeout_seconds: float = Field(default=60, gt=0, le=600)
    index_path: Path = DEFAULT_INDEX_PATH

    @field_validator('url')
    @classmethod
    def url_is_https(cls, value: str) -> str:
        p = urlsplit(value)
        if p.scheme != 'https' or not p.hostname or p.username or p.password or p.query or p.fragment:
            raise ValueError('Expected an HTTPS endpoint without credentials.')
        return value

    @field_validator('model')
    @classmethod
    def model_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError('Model cannot be blank.')
        return value

    @field_validator('api_key')
    @classmethod
    def key_not_blank(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().strip():
            raise ValueError('API key cannot be blank.')
        return value

    @classmethod
    def from_env(cls) -> 'RagSettings':
        try:
            return cls(
                url=os.getenv('IT_EMBEDDING_URL', cls.model_fields['url'].default),
                model=os.environ['IT_EMBEDDING_MODEL'],
                api_key=os.getenv('IT_EMBEDDING_API_KEY') or os.environ['SKYNET_API_KEY'],
                timeout_seconds=os.getenv('IT_EMBEDDING_TIMEOUT_SECONDS', '60'),
                index_path=os.getenv('RAG_INDEX_PATH', str(DEFAULT_INDEX_PATH)),
            )
        except (KeyError, ValueError):
            raise RagError('Configure IT_EMBEDDING_MODEL and embedding API credentials/settings.') from None

    def embedder(self) -> ItEmbedder:
        return ItEmbedder(endpoint_url=self.url, model=self.model,
                          api_key=self.api_key.get_secret_value(), timeout_seconds=self.timeout_seconds)


def build_index(settings: RagSettings, *, knowledge_dir: Path = DEFAULT_KNOWLEDGE_DIR) -> int:
    """Operação administrativa; nunca chamada pela ferramenta de pesquisa."""
    chunks = load_knowledge_chunks(knowledge_dir)
    if not chunks:
        raise RagError('No knowledge documents found.')
    embedder = settings.embedder()
    try:
        index = KnowledgeIndex(chunks, embedder)
        digest = compute_knowledge_hash(knowledge_dir, get_embedder_id(embedder))
        save_stored_index(settings.index_path, digest, chunks, index.vectors)
    except Exception:
        raise RagError('Could not build RAG index; verify embedding service and index path.') from None
    return len(chunks)


def load_index(settings: RagSettings, *, knowledge_dir: Path = DEFAULT_KNOWLEDGE_DIR) -> KnowledgeIndex:
    """Só lê o artefacto. Não cria ficheiros, recalcula vetores ou contacta a API."""
    embedder = settings.embedder()
    try:
        stored = load_stored_index(settings.index_path)
        expected = compute_knowledge_hash(knowledge_dir, get_embedder_id(embedder))
        if stored is None or stored.content_hash != expected:
            raise ValueError('Missing or stale index')
        if not stored.chunks or stored.chunks != load_knowledge_chunks(knowledge_dir):
            raise ValueError('Invalid chunks')
        dimensions = {len(vector) for vector in stored.vectors}
        if len(dimensions) != 1 or 0 in dimensions or any(
            not any(vector) or not all(math.isfinite(value) for value in vector)
            for vector in stored.vectors
        ):
            raise ValueError('Invalid vectors')
        return KnowledgeIndex(stored.chunks, embedder, stored.vectors, stored.content_hash)
    except (OSError, ValueError, TypeError):
        raise RagError('RAG index missing, invalid or outdated; run python -m worker.rag.index.') from None
