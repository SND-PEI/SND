"""Implementação em memória do contrato partilhado, para testes e desenvolvimento."""
from collections.abc import Iterable

from shared.models.plugin import PluginMetadata


class InMemoryPluginRepository:
    def __init__(self, records: Iterable[PluginMetadata] = ()) -> None:
        self._records: dict[str, PluginMetadata] = {}
        for record in records:
            if record.plugin_id in self._records:
                raise ValueError(f"Duplicate plugin_id: {record.plugin_id}")
            self._records[record.plugin_id] = record.model_copy(deep=True)

    async def get_plugin(self, plugin_id: str) -> PluginMetadata | None:
        record = self._records.get(plugin_id)
        return record.model_copy(deep=True) if record is not None else None

    async def list_enabled(self, agent: str | None = None) -> list[PluginMetadata]:
        return [record.model_copy(deep=True)
                for _, record in sorted(self._records.items()) if record.enabled and (agent is None or record.agent == agent)]

    async def set_enabled(self, plugin_id: str, enabled: bool) -> PluginMetadata | None:
        record = self._records.get(plugin_id)
        if record is None:
            return None
        record.enabled = enabled
        return record.model_copy(deep=True)
