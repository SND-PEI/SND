"""Integração de leitura com Proxmox."""
from .client import StorageResources, NodeResources, ProxmoxError, ProxmoxSettings, get_node_resources

__all__ = ["StorageResources", "NodeResources", "ProxmoxError", "ProxmoxSettings", "get_node_resources"]
