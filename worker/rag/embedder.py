"""Turns text into numeric vectors (embeddings) and computes their similarity."""

from collections import Counter
import hashlib
import json
import math
import os
import re
from typing import Protocol
import unicodedata
from urllib import error, request

# Portuguese -> English technical synonyms, so the TfidfEmbedder (offline mode)
# understands requests in Portuguese although the official documentation is in English.
PT_TO_EN_SYNONYMS: dict[str, list[str]] = {
    "rede": ["network"],
    "unica": ["single"],
    "maquina": ["vm", "virtual", "machine"],
    "maquinas": ["vm", "virtual", "machines"],
    "fatia": ["slice", "slices", "s_nssai", "sst"],
    "fatias": ["slice", "slices", "s_nssai", "sst"],
    "antena": ["gnb", "gnbs", "ueransim"],
    "antenas": ["gnb", "gnbs", "ueransim"],
    "estacao": ["gnb", "gnbs"],
    "telemovel": ["ue", "ues", "ue_groups", "ueransim"],
    "telemoveis": ["ue", "ues", "ue_groups", "ueransim"],
    "utilizador": ["ue", "ues", "ue_groups"],
    "utilizadores": ["ue", "ues", "ue_groups"],
    "equipamento": ["ue", "ues"],
    "equipamentos": ["ue", "ues"],
    "privada": ["private"],
    "privado": ["private"],
    "isolamento": ["namespace", "usenamespace"],
    "isolado": ["namespace", "usenamespace"],
    "falha": ["fail", "failure", "troubleshooting"],
    "erro": ["fail", "failure", "troubleshooting"],
    "reservado": ["reserved"],
    "reservados": ["reserved"],
    "valido": ["valid"],
    "validos": ["valid"],
}


class Embedder(Protocol):
    """Contract (interface) every embedder must follow.

    The Retriever works the same with a local embedder on the PC
    or with the IT embedding model.
    """

    def embed(self, texts: list[str]) -> list[list[float]]:
        """Takes a list of texts and returns a list of vectors (lists of floats)."""
        ...


def normalize_vector(vector: list[float]) -> list[float]:
    """Normalizes a vector to length (L2 norm) 1.0.

    The cosine similarity of two normalized vectors is simply
    the sum of their element by element products (dot product).
    """
    norm = math.sqrt(sum(value * value for value in vector))
    if norm == 0.0:
        return vector
    return [value / norm for value in vector]


def cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    """Cosine similarity of two vectors (between -1.0 and 1.0).

    The closer to 1.0, the more alike the two texts are in meaning.
    """
    if len(vec_a) != len(vec_b):
        return 0.0
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    dot_product = sum(a * b for a, b in zip(vec_a, vec_b))
    return dot_product / (norm_a * norm_b)


class TfidfEmbedder:
    """Light embedder in pure Python (TF-IDF) for offline development and tests.

    Needs no GPU or heavy downloads: it builds a vocabulary from the chunks
    of the knowledge base and turns each text into a normalized numeric vector.
    """

    def __init__(self, corpus_texts: list[str]) -> None:
        # Extract the words of each document in the corpus
        tokenized_docs = [self._tokenize(text) for text in corpus_texts]
        doc_count = len(tokenized_docs)

        # Count in how many documents each word appears (Document Frequency)
        doc_freq: Counter[str] = Counter()
        for tokens in tokenized_docs:
            doc_freq.update(set(tokens))

        # Build the sorted list of terms (vocabulary) and the IDF weight of each one:
        # rare, technical words (e.g. "ogstun", "ueransim", "tac") weigh more;
        # very common words weigh less.
        self.vocabulary: list[str] = sorted(doc_freq.keys())
        self.term_to_index: dict[str, int] = {
            term: idx for idx, term in enumerate(self.vocabulary)
        }
        self.idf: list[float] = [
            math.log((1 + doc_count) / (1 + doc_freq[term])) + 1.0
            for term in self.vocabulary
        ]

    @staticmethod
    def _tokenize(text: str) -> list[str]:
        """Removes accents, extracts alphanumeric tokens and expands PT -> EN technical synonyms."""
        ascii_text = (
            unicodedata.normalize("NFKD", text.lower())
            .encode("ascii", "ignore")
            .decode("ascii")
        )
        base_tokens = re.findall(r"[a-z0-9_]+", ascii_text)
        expanded_tokens: list[str] = []
        for token in base_tokens:
            expanded_tokens.append(token)
            synonyms = PT_TO_EN_SYNONYMS.get(token)
            if synonyms:
                expanded_tokens.extend(synonyms)
        return expanded_tokens

    def embed(self, texts: list[str]) -> list[list[float]]:
        """Turns each text into a normalized TF-IDF vector, one dimension per vocabulary term."""
        vectors: list[list[float]] = []

        for text in texts:
            tokens = self._tokenize(text)
            term_counts = Counter(tokens)
            total_terms = len(tokens) or 1

            # Start with zeros, one per vocabulary term
            vec = [0.0] * len(self.vocabulary)

            # Fill in only the positions of the words present in the text (TF * IDF)
            for term, count in term_counts.items():
                idx = self.term_to_index.get(term)
                if idx is not None:
                    tf = count / total_terms
                    vec[idx] = tf * self.idf[idx]

            vectors.append(normalize_vector(vec))

        return vectors


class ItEmbedder:
    """Semantic embeddings from the IT embedding model over HTTP.

    Models supported by the IT server:
    - 'qwen3-embed' (Qwen3 Embedding 4B, 2560 dimensions, best multilingual quality)
    - 'embeddinggemma-2' (EmbeddingGemma 2, 768 dimensions, fast multilingual search)
    """

    def __init__(
        self,
        endpoint_url: str | None = None,
        model: str | None = None,
        api_key: str | None = None,
        timeout_seconds: float = 30.0,
    ) -> None:
        # Endpoint, model ('qwen3-embed' or 'embeddinggemma-2') and key can come from environment variables
        self.endpoint_url = endpoint_url or os.getenv("IT_EMBEDDING_URL", "")
        self.model = model or os.getenv("IT_EMBEDDING_MODEL", "")
        self.api_key = api_key if api_key is not None else os.getenv("IT_EMBEDDING_API_KEY", "")
        self.timeout_seconds = timeout_seconds

    def embed(self, texts: list[str]) -> list[list[float]]:
        """Sends the texts to the IT embedding model and returns the normalized vectors.

        Server failures are passed on; the model is never changed automatically.
        """
        if not texts:
            return []
        if not self.endpoint_url:
            raise ValueError("IT_EMBEDDING_URL is not configured.")

        if not self.model:
            raise ValueError("IT_EMBEDDING_MODEL is not configured.")

        body: dict[str, object] = {"model": self.model, "input": texts}
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        payload = json.dumps(body).encode("utf-8")
        req = request.Request(
            url=self.endpoint_url,
            data=payload,
            headers=headers,
            method="POST",
        )
        try:
            with request.urlopen(req, timeout=self.timeout_seconds) as response:
                data = json.loads(response.read().decode("utf-8"))
        except (error.URLError, TimeoutError, OSError, ValueError):
            raise RuntimeError("Embedding service unavailable or invalid response.") from None

        # Accepts {"embeddings": [[...]]} or {"data": [{"embedding": [...]}]}
        if "embeddings" in data:
            raw_vectors = data["embeddings"]
        elif "data" in data:
            raw_vectors = [item["embedding"] for item in data["data"]]
        else:
            raise ValueError("Unexpected response format from IT embedding endpoint.")

        if not isinstance(raw_vectors, list) or len(raw_vectors) != len(texts):
            raise ValueError("Unexpected embedding count.")
        dimensions = set()
        for vector in raw_vectors:
            if (not isinstance(vector, list) or not vector or any(
                isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x)
                for x in vector
            ) or not any(vector)):
                raise ValueError("Invalid embedding vector.")
            dimensions.add(len(vector))
        if len(dimensions) != 1:
            raise ValueError("Inconsistent embedding dimensions.")
        return [normalize_vector([float(x) for x in vec]) for vec in raw_vectors]


def get_embedder_id(embedder: Embedder | None = None) -> str:
    """Unique id of the active embedding model, used to validate the cache."""
    if isinstance(embedder, ItEmbedder):
        return f"it:{embedder.model}:" + hashlib.sha256(embedder.endpoint_url.encode()).hexdigest()
    if isinstance(embedder, TfidfEmbedder):
        return "tfidf"
    if embedder is not None:
        return getattr(embedder, "model_id", type(embedder).__name__)
    return get_embedder_id(create_default_embedder())


def create_default_embedder(corpus_texts: list[str] | None = None) -> Embedder:
    """The IT model is required. TF-IDF can only be injected explicitly, in tests."""
    if not os.getenv("IT_EMBEDDING_URL", "").strip():
        raise ValueError("IT_EMBEDDING_URL is not configured.")
    if not os.getenv("IT_EMBEDDING_MODEL", "").strip():
        raise ValueError("IT_EMBEDDING_MODEL is not configured.")
    return ItEmbedder()
