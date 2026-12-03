"""Implementações locais explicitamente autorizadas no Planner."""
from shared.interfaces.plugin_repository import PluginRepository
from .proxmox import ProxmoxPlugin
from .rag import RagPlugin
from .registry import PluginRegistry


def create_registry(repository: PluginRepository) -> PluginRegistry:
    """Não consulta a BD nem o Proxmox até load()/execute() serem chamados."""
    return PluginRegistry(repository, {"proxmox": ProxmoxPlugin, "rag": RagPlugin})
