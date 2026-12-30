"""Interfaces independent of the database and the model provider."""
from dataclasses import dataclass
from typing import Callable, Literal, Protocol, Sequence

from pydantic import BaseModel

from shared.interfaces.plugin_repository import PluginRepository


@dataclass(frozen=True)
class PluginTool:
    name: str
    description: str
    input_model: type[BaseModel]
    handler: Callable[[BaseModel], object]
    read_only: bool  # Required for legacy callers; probes must set False explicitly.
    effect: Literal["observation", "active_probe", "mutation"] = "observation"
    # Local, side-effect-free authorization/budget validation before execution starts.
    preflight: Callable[[BaseModel], None] | None = None


class Plugin(Protocol):
    plugin_id: str
    version: str

    def get_tools(self) -> Sequence[PluginTool]:
        """Local definitions and handlers, never code that comes from the database."""
        ...
