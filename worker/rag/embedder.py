"""Transforma texto em vetores numéricos (embeddings) e calcula similaridade."""

from collections import Counter
import json
import math
import os
import re
from typing import Protocol
from urllib import request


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
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    dot_product = sum(a * b for a, b in zip(vec_a, vec_b))
    return dot_product / (norm_a * norm_b)


class ItEmbedder:
    """Gera embeddings semânticos usando o modelo de embedding do IT via HTTP."""

    def __init__(
        self,
        endpoint_url: str | None = None,
        model: str | None = None,
        timeout_seconds: float = 30.0,
    ) -> None:
        # Permite configurar o endpoint e o nome do modelo de embedding do IT por variáveis de ambiente
        self.endpoint_url = endpoint_url or os.getenv("IT_EMBEDDING_URL", "")
        self.model = model or os.getenv("IT_EMBEDDING_MODEL", "")
        self.timeout_seconds = timeout_seconds

    def embed(self, texts: list[str]) -> list[list[float]]:
        """Envia os textos ao modelo de embedding do IT e devolve os vetores normalizados."""
        if not texts:
            return []
        if not self.endpoint_url:
            raise ValueError("IT_EMBEDDING_URL is not configured.")

        body: dict[str, object] = {"input": texts}
        if self.model:
            body["model"] = self.model

        payload = json.dumps(body).encode("utf-8")
        req = request.Request(
            url=self.endpoint_url,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with request.urlopen(req, timeout=self.timeout_seconds) as response:
            data = json.loads(response.read().decode("utf-8"))

        # Normaliza cada vetor devolvido pelo modelo para garantir consistência
        return [normalize_vector(vec) for vec in data["embeddings"]]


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
        """Converte texto em minúsculas e extrai tokens alfanuméricos (incluindo termos como 5g, s1, v2)."""
        return re.findall(r"[a-z0-9_]+", text.lower())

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
