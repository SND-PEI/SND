"""Local implementations explicitly allowed in the Planner."""
from shared.interfaces.plugin_repository import PluginRepository
from .proxmox import ProxmoxPlugin
from .rag import RagPlugin
from .registry import PluginRegistry


def create_registry(repository: PluginRepository) -> PluginRegistry:
    """Doesn't touch the DB or Proxmox until load()/execute() are called."""
    return PluginRegistry(repository, {"proxmox": ProxmoxPlugin, "rag": RagPlugin})
