"""Pesquisa documental read-only, reutilizando o RAG das branches da equipa."""
from dataclasses import asdict
from pydantic import BaseModel, ConfigDict, Field, field_validator
from shared.models.plugin import PluginMetadata
from worker.rag import retrieve_for_agent
from worker.rag.retriever import KnowledgeIndex
from worker.rag.runtime import RagSettings, load_index
from .contracts import PluginTool


class SearchArguments(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    query: str = Field(min_length=1, max_length=4000)
    top_k: int = Field(default=6, ge=1, le=10)

    @field_validator('query')
    @classmethod
    def not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError('Query cannot be blank.')
        return value


class RagConfig(BaseModel):
    # Caminhos, credenciais e modelo são configuração de infraestrutura, não argumentos LLM.
    model_config = ConfigDict(extra='forbid')


class RagPlugin:
    plugin_id = 'rag'
    version = '1.0.0'

    def __init__(self, metadata: PluginMetadata, *, index: KnowledgeIndex | None = None, include_diagnosis: bool = False):
        RagConfig.model_validate(metadata.config)
        self._index = index if index is not None else load_index(RagSettings.from_env())
        if not include_diagnosis:
            # Keep diagnostic-only material out of Planner rankings, reusing vectors.
            selected = [(chunk, vector) for chunk, vector in zip(self._index.chunks, self._index.vectors)
                        if not chunk.source.startswith('snd_diagnosis_')]
            self._index = KnowledgeIndex([c for c, _ in selected], self._index.embedder,
                                         [v for _, v in selected], self._index.content_hash)

    def get_tools(self) -> list[PluginTool]:
        return [PluginTool(
            'search', 'Search SND technical documentation for Open5GS, UERANSIM and NetworkSpec rules. '
            'Returns source sections and similarity scores, not live infrastructure state. '
            'Scores are similarities, not confidence probabilities.',
            SearchArguments, self.search, True,
        )]

    def search(self, arguments: SearchArguments) -> dict:
        # O Registry executa handlers síncronos numa thread, sem bloquear o event loop.
        result = retrieve_for_agent(arguments.query, top_k=arguments.top_k, index=self._index)
        return {'query': result['query'], 'context': result['context'], 'sections': [
            {**asdict(item.chunk), 'score': item.score} for item in result['sections']
        ]}
