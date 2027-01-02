"""Loading plugins and running their tools."""
import asyncio
from unittest.mock import Mock

import pytest
from pydantic import BaseModel, ConfigDict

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


def test_handler_error_does_not_expose_credentials():
    registry, plugin = setup_registry()
    plugin.read.side_effect = RuntimeError("secret token")
    asyncio.run(registry.load())
    with pytest.raises(RegistryError) as error:
        asyncio.run(registry.execute("example__list_items", {}))
    assert "secret" not in str(error.value)


def failing_registry(error):
    def factory(metadata):
        raise error
    return PluginRegistry(InMemoryPluginRepository([record()]), {"example": factory})


def test_init_failure_hides_message_of_unknown_errors(caplog):
    registry = failing_registry(ValueError("https://user:token-secret@host/api"))
    with caplog.at_level("ERROR", logger="worker.plugins.registry"):
        with pytest.raises(RegistryError):
            asyncio.run(registry.load())
    assert "ValueError" in caplog.text
    assert "token-secret" not in caplog.text
