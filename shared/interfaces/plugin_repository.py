from typing import Protocol

from shared.models.plugin import PluginMetadata


class PluginRepository(Protocol):

    async def get_plugin(
        self, plugin_id: str
    ) -> PluginMetadata | None:
        ...

    async def list_enabled(
        self, agent: str | None = None
    ) -> list[PluginMetadata]:
        ...

    async def set_enabled(
        self, plugin_id: str, enabled: bool
    ) -> PluginMetadata | None:
        ...
