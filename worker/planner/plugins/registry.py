"""Planner compatibility facade: observations only, never active probes."""
from worker.plugins.registry import PluginRegistry as SharedPluginRegistry, RegistryError


class PluginRegistry(SharedPluginRegistry):
    def __init__(self, repository, factories):
        super().__init__(repository, factories, agent='planner', allowed_effects=frozenset({'observation'}))

    def list_tools(self) -> list[dict]:
        # Preserve the Planner's public descriptor format.
        return [{key: value for key, value in item.items() if key != 'effect'}
                for item in super().list_tools()]


__all__ = ['PluginRegistry', 'RegistryError']
