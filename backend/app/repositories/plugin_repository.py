from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.plugin import Plugin
from shared.models.plugin import PluginMetadata


class SQLAlchemyPluginRepository:

    def __init__(self, db: AsyncSession):
        self.db = db

    @staticmethod
    def _to_metadata(plugin: Plugin) -> PluginMetadata:
        return PluginMetadata.model_validate(
            plugin,
            from_attributes=True,
        )

    async def get_plugin(
        self,
        plugin_id: str,
    ) -> PluginMetadata | None:
        plugin = await self.db.get(Plugin, plugin_id)

        if plugin is None:
            return None

        return self._to_metadata(plugin)

    async def list_enabled(self, agent: str | None = None) -> list[PluginMetadata]:
        statement = select(Plugin).where(Plugin.enabled.is_(True))
        if agent is not None:
            statement = statement.where(Plugin.agent == agent)
        result = await self.db.execute(statement)

        return [
            self._to_metadata(plugin)
            for plugin in result.scalars().all()
        ]

    async def set_enabled(
        self,
        plugin_id: str,
        enabled: bool,
    ) -> PluginMetadata | None:
        plugin = await self.db.get(Plugin, plugin_id)

        if plugin is None:
            return None

        plugin.enabled = enabled

        await self.db.flush()
        await self.db.refresh(plugin)

        return self._to_metadata(plugin)
