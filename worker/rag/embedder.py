"""Transforma texto em vetores numéricos (embeddings) e calcula similaridade."""

from collections import Counter
import hashlib
import json
import math
import os
import re
from typing import Protocol
import unicodedata
from urllib import error, request

# Mapa de sinónimos técnicos Português -> Inglês para que o TfidfEmbedder (modo offline)
# compreenda pedidos em Português mesmo estando a documentação oficial em Inglês.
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
    """Contrato (interface) que qualquer gerador de embeddings tem de seguir.

    Assim, o Retriever funciona exatamente igual quer usemos um embedder local no PC
    ou o modelo de embedding do IT.
    """

    def embed(self, texts: list[str]) -> list[list[float]]:
        """Recebe uma lista de textos e devolve uma lista de vetores (listas de floats)."""
        ...


def normalize_vector(vector: list[float]) -> list[float]:
    """Normaliza um vetor para ter comprimento (norma L2) igual a 1.0.

    Quando dois vetores estão normalizados, a similaridade de cosseno entre eles
    é simplesmente a soma da multiplicação elemento a elemento (produto interno).
    """
    norm = math.sqrt(sum(value * value for value in vector))
    if norm == 0.0:
        return vector
    return [value / norm for value in vector]


def cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    """Calcula a similaridade de cosseno entre dois vetores (entre -1.0 e 1.0).

    Quanto mais perto de 1.0, mais parecidos são os significados dos dois textos.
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
    """Embedder leve em Python puro (TF-IDF) para desenvolvimento e testes offline imediatos.

    Não requer GPU nem downloads pesados: constrói um vocabulário a partir dos chunks
    da base de conhecimento e converte cada texto num vetor numérico normalizado.
    """

    def __init__(self, corpus_texts: list[str]) -> None:
        # Extrai as palavras de cada documento do corpus
        tokenized_docs = [self._tokenize(text) for text in corpus_texts]
        doc_count = len(tokenized_docs)

        # Conta em quantos documentos cada palavra aparece (Document Frequency)
        doc_freq: Counter[str] = Counter()
        for tokens in tokenized_docs:
            doc_freq.update(set(tokens))

        # Cria a lista ordenada de termos (vocabulário) e calcula o peso IDF de cada termo:
        # Palavras raras e técnicas (ex: "ogstun", "ueransim", "tac") ganham peso maior;
        # palavras muito comuns ganham peso menor.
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
        """Remove acentos, extrai tokens alfanuméricos e expande sinónimos técnicos PT -> EN."""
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
        """Converte cada texto num vetor TF-IDF normalizado com a dimensão do vocabulário."""
        vectors: list[list[float]] = []

        for text in texts:
            tokens = self._tokenize(text)
            term_counts = Counter(tokens)
            total_terms = len(tokens) or 1

            # Inicializa o vetor todo a zeros com o tamanho do vocabulário
            vec = [0.0] * len(self.vocabulary)

            # Preenche apenas as posições das palavras presentes no texto (TF * IDF)
            for term, count in term_counts.items():
                idx = self.term_to_index.get(term)
                if idx is not None:
                    tf = count / total_terms
                    vec[idx] = tf * self.idf[idx]

            vectors.append(normalize_vector(vec))

        return vectors


class ItEmbedder:
    """Gera embeddings semânticos usando o modelo de embedding do IT via HTTP.

    Modelos suportados no servidor do IT:
    - 'qwen3-embed' (Qwen3 Embedding 4B, 2560 dimensões, máxima qualidade multilingue)
    - 'embeddinggemma-2' (EmbeddingGemma 2, 768 dimensões, pesquisa rápida multilingue)
    """

    def __init__(
        self,
        endpoint_url: str | None = None,
        model: str | None = None,
        api_key: str | None = None,
        timeout_seconds: float = 30.0,
    ) -> None:
        # Permite configurar endpoint, modelo ('qwen3-embed' ou 'embeddinggemma-2') e chave por variáveis de ambiente
        self.endpoint_url = endpoint_url or os.getenv("IT_EMBEDDING_URL", "")
        self.model = model or os.getenv("IT_EMBEDDING_MODEL", "")
        self.api_key = api_key if api_key is not None else os.getenv("IT_EMBEDDING_API_KEY", "")
        self.timeout_seconds = timeout_seconds

    def embed(self, texts: list[str]) -> list[list[float]]:
        """Envia os textos ao modelo de embedding do IT e devolve os vetores normalizados.

        Falhas do servidor são propagadas; nunca muda o modelo automaticamente.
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

        # Suporta respostas com {"embeddings": [[...]]} ou formato {"data": [{"embedding": [...]}]}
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
    """Devolve um identificador único do modelo de embedding ativo para validar a cache."""
    if isinstance(embedder, ItEmbedder):
        return f"it:{embedder.model}:" + hashlib.sha256(embedder.endpoint_url.encode()).hexdigest()
    if isinstance(embedder, TfidfEmbedder):
        return "tfidf"
    if embedder is not None:
        return getattr(embedder, "model_id", type(embedder).__name__)
    return get_embedder_id(create_default_embedder())


def create_default_embedder(corpus_texts: list[str] | None = None) -> Embedder:
    """Modelo IT obrigatório. TF-IDF só pode ser injetado explicitamente em testes."""
    if not os.getenv("IT_EMBEDDING_URL", "").strip():
        raise ValueError("IT_EMBEDDING_URL is not configured.")
    if not os.getenv("IT_EMBEDDING_MODEL", "").strip():
        raise ValueError("IT_EMBEDDING_MODEL is not configured.")
    return ItEmbedder()
