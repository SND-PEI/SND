import asyncio
from dataclasses import replace
from unittest.mock import AsyncMock, Mock

import pytest
from pydantic import BaseModel, ConfigDict, ValidationError

from shared.models.plugin import PluginMetadata
from worker.planner.plugins import InMemoryPluginRepository, PluginRegistry, PluginTool, RegistryError


class Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid")
    limit: int = 1


class ExamplePlugin:
    plugin_id = "example"
    version = "1.0.0"

    def __init__(self):
        self.read = Mock(return_value={"items": []})
        self.write = Mock()

    def get_tools(self):
        return [
            PluginTool("list_items", "List items", Arguments, self.read, True),
            PluginTool("delete_item", "Delete item", Arguments, self.write, False),
        ]


def record(**changes):
    return PluginMetadata(**{
        "plugin_id": "example", "name": "Example", "description": "Test plugin",
        "version": "1.0.0", "enabled": True, **changes,
    })


def setup_registry(records=None):
    plugin = ExamplePlugin()
    registry = PluginRegistry(
        InMemoryPluginRepository(records if records is not None else [record()]),
        {"example": lambda metadata: plugin},
    )
    return registry, plugin


def test_repository_filters_sorts_and_rejects_duplicates():
    repo = InMemoryPluginRepository([record(plugin_id="z"), record(plugin_id="a"), record(enabled=False)])
    assert [r.plugin_id for r in asyncio.run(repo.list_enabled())] == ["a", "z"]
    with pytest.raises(ValueError, match="Duplicate"):
        InMemoryPluginRepository([record(), record()])


def test_discovery_and_execution():
    registry, plugin = setup_registry()
    asyncio.run(registry.load())
    tools = registry.list_tools()
    assert [t["name"] for t in tools] == ["example__list_items"]
    assert tools[0]["input_schema"]["additionalProperties"] is False
    assert asyncio.run(registry.execute("example__list_items", {"limit": 2})) == {"items": []}
    assert plugin.read.call_args.args[0].limit == 2
    plugin.write.assert_not_called()


def test_disabled_plugin_is_not_initialized():
    factory = Mock()
    registry = PluginRegistry(InMemoryPluginRepository([record(enabled=False)]), {"example": factory})
    asyncio.run(registry.load())
    assert registry.list_tools() == []
    factory.assert_not_called()


@pytest.mark.parametrize("name", ["example__delete_item", "missing", "example__unknown"])
def test_unavailable_tools_cannot_execute(name):
    registry, plugin = setup_registry()
    asyncio.run(registry.load())
    with pytest.raises(RegistryError):
        asyncio.run(registry.execute(name, {}))
    plugin.write.assert_not_called()
    plugin.read.assert_not_called()


@pytest.mark.parametrize("arguments", [{"limit": "2"}, {"limit": True}, {"unexpected": 1}])
def test_invalid_arguments_do_not_reach_handler(arguments):
    registry, plugin = setup_registry()
    asyncio.run(registry.load())
    with pytest.raises(ValidationError):
        asyncio.run(registry.execute("example__list_items", arguments))
    plugin.read.assert_not_called()


@pytest.mark.parametrize("records", [[record(plugin_id="missing")], [record(version="2.0.0")]])
def test_unavailable_implementation_or_version_blocks_loading(records):
    registry, _ = setup_registry(records)
    with pytest.raises(RegistryError):
        asyncio.run(registry.load())
    with pytest.raises(RegistryError):
        registry.list_tools()


def test_repository_failure_is_not_an_empty_registry_and_clears_old_tools():
    repo = Mock()
    repo.list_enabled = AsyncMock()
    repo.list_enabled.return_value = [record()]
    registry = PluginRegistry(repo, {"example": lambda metadata: ExamplePlugin()})
    asyncio.run(registry.load())
    repo.list_enabled.side_effect = RuntimeError("secret connection URL")
    with pytest.raises(RegistryError, match="Could not load") as error:
        asyncio.run(registry.load())
    assert "secret" not in str(error.value)
    with pytest.raises(RegistryError):
        asyncio.run(registry.execute("example__list_items", {}))


def test_duplicate_tool_is_rejected():
    registry, plugin = setup_registry()
    tool = plugin.get_tools()[0]
    plugin.get_tools = lambda: [tool, tool]
    with pytest.raises(RegistryError, match="Duplicate tool"):
        asyncio.run(registry.load())


def test_invalid_input_contract_is_rejected():
    registry, plugin = setup_registry()
    tool = replace(plugin.get_tools()[0], input_model=BaseModel)
    plugin.get_tools = lambda: [tool]
    with pytest.raises(RegistryError, match="extra='forbid'"):
        asyncio.run(registry.load())


@pytest.mark.parametrize("result", [object(), float("nan")])
def test_non_json_results_rejected(result):
    registry, plugin = setup_registry()
    plugin.read.return_value = result
    asyncio.run(registry.load())
    with pytest.raises(RegistryError, match="execution failed"):
        asyncio.run(registry.execute("example__list_items", {}))


def test_handler_error_does_not_expose_credentials():
    registry, plugin = setup_registry()
    plugin.read.side_effect = RuntimeError("secret token")
    asyncio.run(registry.load())
    with pytest.raises(RegistryError) as error:
        asyncio.run(registry.execute("example__list_items", {}))
    assert "secret" not in str(error.value)


def test_registry_requires_loading():
    registry, _ = setup_registry()
    with pytest.raises(RegistryError):
        registry.list_tools()


def test_async_handler_is_awaited_and_errors_are_sanitized():
    registry, plugin = setup_registry()
    plugin.read = AsyncMock(return_value={"cpu": 32})
    asyncio.run(registry.load())
    assert asyncio.run(registry.execute("example__list_items", {})) == {"cpu": 32}
    plugin.read.assert_awaited_once()
    plugin.read.side_effect = RuntimeError("secret password")
    with pytest.raises(RegistryError, match="execution failed") as error:
        asyncio.run(registry.execute("example__list_items", {}))
    assert "secret" not in str(error.value)


def test_metadata_config_is_passed_to_factory_without_exposing_it_in_tools():
    factory = Mock(return_value=ExamplePlugin())
    registry = PluginRegistry(InMemoryPluginRepository([record(config={"node": "flux-node5"})]),
                              {"example": factory})
    asyncio.run(registry.load())
    assert factory.call_args.args[0].config == {"node": "flux-node5"}
    assert "config" not in registry.list_tools()[0]


def test_shared_repository_enable_disable_and_reload():
    async def check():
        repo = InMemoryPluginRepository([record()])
        registry = PluginRegistry(repo, {"example": lambda metadata: ExamplePlugin()})
        await registry.load()
        assert registry.list_tools()
        await repo.set_enabled("example", False)
        await registry.load()
        assert registry.list_tools() == []
        assert (await repo.get_plugin("example")).enabled is False
        assert await repo.get_plugin("missing") is None
        assert await repo.set_enabled("missing", True) is None
        await repo.set_enabled("example", True)
        await registry.load()
        assert registry.list_tools()
    asyncio.run(check())


@pytest.mark.parametrize("plugin_id", ["bad id", "bad__id", "../bad"])
def test_invalid_database_plugin_ids_rejected(plugin_id):
    registry, _ = setup_registry([record(plugin_id=plugin_id)])
    with pytest.raises(RegistryError, match="Invalid plugin ID"):
        asyncio.run(registry.load())


def failing_registry(error):
    def factory(metadata):
        raise error
    return PluginRegistry(InMemoryPluginRepository([record()]), {"example": factory})


def test_init_failure_logs_public_cause_without_exposing_it(caplog):
    from worker.rag.runtime import RagError
    registry = failing_registry(RagError("RAG index missing, invalid or outdated; run python -m worker.rag.index."))
    with caplog.at_level("ERROR", logger="worker.plugins.registry"):
        with pytest.raises(RegistryError) as error:
            asyncio.run(registry.load())
    assert str(error.value) == "Could not initialize plugin: example"
    assert error.value.__cause__ is None and error.value.__suppress_context__
    assert "RagError: RAG index missing" in caplog.text
    assert "python -m worker.rag.index" in caplog.text


def test_init_failure_hides_message_of_unknown_errors(caplog):
    registry = failing_registry(ValueError("https://user:token-secret@host/api"))
    with caplog.at_level("ERROR", logger="worker.plugins.registry"):
        with pytest.raises(RegistryError):
            asyncio.run(registry.load())
    assert "ValueError" in caplog.text
    assert "token-secret" not in caplog.text


def test_proxmox_errors_are_public_but_planner_errors_are_not():
    from infrastructure.proxmox.client import ProxmoxAuthenticationError, ProxmoxError
    from worker.planner.client import PlannerError
    assert ProxmoxError.public_message and ProxmoxAuthenticationError.public_message
    assert not getattr(PlannerError, "public_message", False)
