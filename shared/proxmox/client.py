"""Async Proxmox JSON API transport; no VM mutation operations."""

from pathlib import Path
from typing import Any, Self

import httpx

from shared.config.proxmox import ProxmoxSettings, load_proxmox_settings
from shared.proxmox.errors import (
    ProxmoxAPIError,
    ProxmoxAuthenticationError,
    ProxmoxConnectionError,
    ProxmoxPermissionError,
    ProxmoxResponseError,
    ProxmoxTimeoutError,
)


class ProxmoxClient:
    """Owns its HTTP connection pool; use as an async context manager."""

    def __init__(self, settings: ProxmoxSettings, *, transport: httpx.AsyncBaseTransport | None = None):
        host = settings.host
        if (host.scheme != "https" or host.username or host.password
                or host.query or host.fragment or host.path not in (None, "", "/")):
            raise ValueError("Proxmox host must be an HTTPS server URL without credentials, path, query or fragment")
        self._settings = settings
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

    async def _send(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            response = await self._http.request(method, path, **kwargs)
        except httpx.TimeoutException:
            raise ProxmoxTimeoutError("Proxmox request timed out") from None
        except httpx.RequestError:
            raise ProxmoxConnectionError("Cannot reach Proxmox; check network and TLS configuration") from None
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

    async def _get(self, path: str) -> Any:
        if self._settings.auth_method != "token":
            raise ProxmoxAuthenticationError("Password authentication is not available yet")
        secret = self._settings.token_secret.get_secret_value()
        return await self._send("GET", path, headers={
            "Authorization": f"PVEAPIToken={self._settings.token_id}={secret}",
        })
