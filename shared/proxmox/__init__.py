"""Proxmox integration shared by backend services and deployment workers."""

from shared.proxmox.client import ProxmoxClient

__all__ = ["ProxmoxClient"]
