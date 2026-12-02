"""Registry wired to the actual SQLAlchemy repository, using a mocked DB session."""
import asyncio
from unittest.mock import AsyncMock, MagicMock

from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel, ConfigDict

from app.models.plugin import Plugin as PluginRow
from app.repositories.plugin_repository import SQLAlchemyPluginRepository
from worker.planner.plugins import PluginRegistry, PluginTool


class NoArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")


def test_registry_loads_sqlalchemy_metadata_and_executes_async_tool():
    session = AsyncMock(spec=AsyncSession)
    result = MagicMock()
    result.scalars.return_value.all.return_value = [PluginRow(
        plugin_id="proxmox", name="Proxmox", description="Resources", version="1.0",
        enabled=True, config={"node": "flux-node5"})]
    session.execute.return_value = result

    class TestPlugin:
        plugin_id = "proxmox"
        version = "1.0"

        def __init__(self, metadata):
            self.node = metadata.config["node"]

        async def resources(self, arguments):
            return {"node": self.node, "cpu_logical_count": 32}

        def get_tools(self):
            return [PluginTool("resources", "Observed resources", NoArguments, self.resources, True)]

    async def check():
        registry = PluginRegistry(SQLAlchemyPluginRepository(session), {"proxmox": TestPlugin})
        await registry.load()
        assert await registry.execute("proxmox__resources", {}) == {
            "node": "flux-node5", "cpu_logical_count": 32}
    asyncio.run(check())
    session.execute.assert_awaited_once()
    session.commit.assert_not_awaited()
    session.flush.assert_not_awaited()
    session.add.assert_not_called()
