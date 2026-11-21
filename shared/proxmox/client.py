"""Async Proxmox JSON API transport; no VM mutation operations."""

import asyncio
from dataclasses import dataclass
from pathlib import Path
from time import monotonic
from typing import Any, Self
from urllib.parse import quote

import httpx
from pydantic import SecretStr

from shared.config.proxmox import ProxmoxSettings, load_proxmox_settings
from shared.proxmox.errors import (
    ProxmoxAPIError,
    ProxmoxAuthenticationError,
    ProxmoxConnectionError,
    ProxmoxPermissionError,
    ProxmoxResponseError,
    ProxmoxTimeoutError,
)


@dataclass(frozen=True)
class _Session:
    ticket: SecretStr
    csrf: SecretStr
    expires_at: float


class ProxmoxClient:
    """Owns its HTTP connection pool; use as an async context manager."""

    def __init__(self, settings: ProxmoxSettings, *, transport: httpx.AsyncBaseTransport | None = None):
        host = settings.host
        if (host.scheme != "https" or host.username or host.password
                or host.query or host.fragment or host.path not in (None, "", "/")):
            raise ValueError("Proxmox host must be an HTTPS server URL without credentials, path, query or fragment")
        self._settings = settings
        self._session: _Session | None = None
        self._login_lock = asyncio.Lock()
        self._http = httpx.AsyncClient(
            base_url=f"{str(host).rstrip('/')}/api2/json/",
            verify=settings.verify_tls,
            timeout=settings.timeout,
            follow_redirects=False,
            trust_env=False,
            transport=transport,
        )

    @classmethod
    def from_env(cls, env_file: str | Path | None = None, **kwargs: Any) -> Self:
        """Explicit bridge from shared environment configuration to the client."""
        return cls(load_proxmox_settings(env_file), **kwargs)

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *args: Any) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._http.aclose()
        self._session = None

    async def _send(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            response = await self._http.request(method, path, **kwargs)
        except httpx.TimeoutException:
            raise ProxmoxTimeoutError("Proxmox request timed out") from None
        except httpx.RequestError:
            raise ProxmoxConnectionError("Cannot reach Proxmox; check network and TLS configuration") from None
        except UnicodeEncodeError:
            raise ProxmoxAuthenticationError("Proxmox authentication contains unsupported header characters") from None
        if response.status_code == 401:
            raise ProxmoxAuthenticationError("Proxmox rejected authentication")
        if response.status_code == 403:
            raise ProxmoxPermissionError("Proxmox denied permission for this operation")
        if not response.is_success:
            raise ProxmoxAPIError(response.status_code)
        try:
            payload = response.json()
        except ValueError:
            raise ProxmoxResponseError("Proxmox returned invalid JSON") from None
        if not isinstance(payload, dict) or "data" not in payload:
            raise ProxmoxResponseError("Proxmox response is missing the data envelope")
        return payload["data"]

    async def _ensure_session(self) -> _Session:
        # One login per client even when several queries arrive simultaneously.
        async with self._login_lock:
            if self._session is not None and monotonic() < self._session.expires_at:
                return self._session
            self._session = None
            started_at = monotonic()
            data = await self._send("POST", "access/ticket", data={
                "username": self._settings.username,
                "password": self._settings.password.get_secret_value(),
            })
            if not isinstance(data, dict):
                raise ProxmoxResponseError("Proxmox returned an invalid login response")
            ticket = data.get("ticket")
            csrf = data.get("CSRFPreventionToken")
            if data.get("NeedTFA") or (isinstance(ticket, str) and ticket.startswith("PVE:tfa")):
                raise ProxmoxAuthenticationError("Interactive MFA is required; configure a supported non-interactive account or API token")
            if not all(isinstance(value, str) and value and value.isascii()
                       and not any(ord(char) < 33 or ord(char) == 127 or char == ";" for char in value)
                       for value in (ticket, csrf)):
                raise ProxmoxResponseError("Proxmox login response is missing valid ticket or CSRF credentials")
            # Tickets last two hours; obtain a fresh session ten minutes early.
            self._session = _Session(SecretStr(ticket), SecretStr(csrf), started_at + 110 * 60)
            return self._session

    async def _auth_headers(self) -> tuple[dict[str, str], _Session | None]:
        if self._settings.auth_method == "token":
            secret = self._settings.token_secret.get_secret_value()
            return {"Authorization": f"PVEAPIToken={self._settings.token_id}={secret}"}, None
        session = await self._ensure_session()
        return {
            "Cookie": f"PVEAuthCookie={session.ticket.get_secret_value()}",
            "CSRFPreventionToken": session.csrf.get_secret_value(),
        }, session

    async def _get(self, path: str) -> Any:
        headers, session = await self._auth_headers()
        try:
            return await self._send("GET", path, headers=headers)
        except ProxmoxAuthenticationError:
            if session is None:
                raise
            # Retry only read requests, once. Never replay login or mutations.
            if self._session is session:
                self._session = None
        headers, _ = await self._auth_headers()
        return await self._send("GET", path, headers=headers)

    @staticmethod
    def _object(data: Any) -> dict[str, Any]:
        if not isinstance(data, dict):
            raise ProxmoxResponseError("Proxmox returned an unexpected object response")
        return data

    @staticmethod
    def _objects(data: Any) -> list[dict[str, Any]]:
        if not isinstance(data, list) or not all(isinstance(item, dict) for item in data):
            raise ProxmoxResponseError("Proxmox returned an unexpected list response")
        return data

    def _node_path(self) -> str:
        node = self._settings.node
        if node in (".", "..") or any(char.isspace() or char in "/\\" for char in node):
            raise ValueError("Configured Proxmox node must be a single nonblank path segment")
        return f"nodes/{quote(node, safe='')}"

    async def list_nodes(self) -> list[dict[str, Any]]:
        """List accessible nodes; also serves as a read-only connectivity check."""
        return self._objects(await self._get("nodes"))

    async def get_node_resources(self) -> dict[str, Any]:
        """Return the configured node's status, retaining Proxmox field names/units."""
        return self._object(await self._get(f"{self._node_path()}/status"))

    async def list_vms(self) -> list[dict[str, Any]]:
        """List QEMU VMs/templates on the configured node, not LXC containers.

        Proxmox permissions control visibility; results are not pool-filtered.
        """
        return self._objects(await self._get(f"{self._node_path()}/qemu"))

    async def get_vm_status(self, vm_id: int) -> dict[str, Any]:
        """Read a VM's current status on the configured node."""
        if type(vm_id) is not int or vm_id <= 0:
            raise ValueError("VM ID must be a positive integer")
        return self._object(await self._get(f"{self._node_path()}/qemu/{vm_id}/status/current"))
