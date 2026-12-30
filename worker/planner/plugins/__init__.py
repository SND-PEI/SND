"""Public API of the Planner's Plugin Registry."""
from .contracts import Plugin, PluginRepository, PluginTool
from .registry import PluginRegistry, RegistryError
from .repository import InMemoryPluginRepository

__all__ = [
    "Plugin", "PluginRepository", "PluginTool", "PluginRegistry",
    "RegistryError", "InMemoryPluginRepository",
]

from .bootstrap import create_registry
from .proxmox import ProxmoxPlugin

__all__ += ["create_registry", "ProxmoxPlugin"]

from .rag import RagPlugin

__all__ += ["RagPlugin"]
