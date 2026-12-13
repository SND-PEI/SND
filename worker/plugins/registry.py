"""Shared discovery and execution with explicit observation/probe policies."""
import asyncio
import inspect
import json
import logging
import re
from collections.abc import Mapping
from typing import Callable

from pydantic import BaseModel

from shared.models.plugin import PluginMetadata

from .contracts import Plugin, PluginRepository, PluginTool


logger = logging.getLogger(__name__)


class RegistryError(RuntimeError):
    """Erro público: não expõe exceções de fornecedores ou credenciais."""


def _cause(error: Exception) -> str:
    """For the server log: the type always; the message only from errors that declare it safe."""
    if getattr(type(error), "public_message", False):
        return f"{type(error).__name__}: {error}"
    return f"{type(error).__name__} (message hidden: it may contain provider details)"


class PluginRegistry:
    def __init__(
        self, repository: PluginRepository, factories: Mapping[str, Callable[[PluginMetadata], Plugin]], *,
        agent: str | None = None,
        allowed_effects: frozenset[str] = frozenset({"observation"}),
    ) -> None:
        if not isinstance(allowed_effects, frozenset) or not allowed_effects <= {"observation", "active_probe"}:
            raise ValueError("Only observations and explicitly authorized active probes are supported.")
        self._agent = agent
        self._allowed_effects = allowed_effects
        self._repository = repository
        # Lista explícita de implementações autorizadas, definida pela aplicação.
        self._factories = dict(factories)
        self._tools: dict[str, PluginTool] = {}
        self._loaded = False

    async def load(self) -> None:
        """Carregar no arranque. Uma falha deixa o Registry indisponível."""
        self._loaded = False
        self._tools = {}
        tools: dict[str, PluginTool] = {}
        try:
            records = await self._repository.list_enabled(self._agent) if self._agent else await self._repository.list_enabled()
        except Exception:
            raise RegistryError("Could not load plugin records.") from None
        seen_plugins: set[str] = set()
        for record in records:
            if self._agent and record.agent != self._agent:
                continue
            if record.enabled is not True:
                continue
            if not re.fullmatch(r"[a-z][a-z0-9_-]*", record.plugin_id) or "__" in record.plugin_id:
                raise RegistryError("Invalid plugin ID.")
            if record.plugin_id in seen_plugins:
                raise RegistryError(f"Duplicate plugin: {record.plugin_id}")
            seen_plugins.add(record.plugin_id)
            factory = self._factories.get(record.plugin_id)
            if factory is None:
                raise RegistryError(f"Plugin is not installed: {record.plugin_id}")
            try:
                plugin = factory(record.model_copy(deep=True))
                if plugin.plugin_id != record.plugin_id or plugin.version != record.version:
                    raise RegistryError(f"Plugin identity/version mismatch: {record.plugin_id}")
                definitions = list(plugin.get_tools())
            except RegistryError:
                raise
            except Exception as error:
                logger.error("Could not initialize plugin %s: %s", record.plugin_id, _cause(error))
                raise RegistryError(f"Could not initialize plugin: {record.plugin_id}") from None
            seen_names: set[str] = set()
            for tool in definitions:
                if not re.fullmatch(r"[a-z][a-z0-9_]*", tool.name) or "__" in tool.name:
                    raise RegistryError("Invalid tool name.")
                if "__" in record.plugin_id:
                    raise RegistryError("Plugin IDs cannot contain '__'.")
                if tool.name in seen_names:
                    raise RegistryError(f"Duplicate tool in plugin: {record.plugin_id}")
                seen_names.add(tool.name)
                if tool.effect not in {"observation", "active_probe", "mutation"}:
                    raise RegistryError("Invalid tool effect.")
                if tool.effect not in self._allowed_effects:
                    continue
                if tool.effect == "observation" and tool.read_only is not True:
                    continue  # Preserve legacy Planner filtering of non-read-only tools.
                if tool.effect == "active_probe" and tool.read_only is not False:
                    raise RegistryError("Active probes must explicitly declare read_only=False.")
                if (not isinstance(tool.input_model, type)
                    or not issubclass(tool.input_model, BaseModel)
                    or tool.input_model.model_config.get("extra") != "forbid"
                    or not callable(tool.handler)
                    or (tool.preflight is not None and not callable(tool.preflight))):
                    raise RegistryError("Tools require a callable and an input model with extra='forbid'.")
                tools[f"{record.plugin_id}__{tool.name}"] = tool
        self._tools = tools
        self._loaded = True

    def list_tools(self) -> list[dict]:
        """Descritores JSON independentes de OpenAI ou de outro fornecedor."""
        self._require_loaded()
        return [
            {
                "name": name,
                "description": tool.description,
                "input_schema": tool.input_model.model_json_schema(),
                "read_only": tool.read_only,
                "effect": tool.effect,
            }
            for name, tool in sorted(self._tools.items())
        ]

    async def execute(self, name: str, arguments: dict, *, on_started=None) -> object:
        self._require_loaded()
        tool = self._tools.get(name)
        if tool is None:
            raise RegistryError("Unknown or unavailable tool.")
        # ValidationError preserva os caminhos dos argumentos para correção.
        validated = tool.input_model.model_validate(arguments, strict=True)
        try:
            if tool.preflight is not None:
                tool.preflight(validated)
        except Exception:
            raise RegistryError(f"Tool call rejected: {name}") from None
        if on_started is not None:
            on_started(validated.model_dump(mode="json"))
        try:
            if inspect.iscoroutinefunction(tool.handler):
                result = await tool.handler(validated)
            else:
                result = await asyncio.to_thread(tool.handler, validated)
                if inspect.isawaitable(result):
                    result = await result
            # Validar e copiar o resultado para que seja transportável como JSON.
            return json.loads(json.dumps(result, allow_nan=False))
        except Exception:
            raise RegistryError(f"Tool execution failed: {name}") from None

    def _require_loaded(self) -> None:
        if not self._loaded:
            raise RegistryError("Plugin Registry has not loaded successfully.")
