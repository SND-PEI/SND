"""Safe client errors: never include credentials or raw server responses."""


class ProxmoxError(Exception):
    """Base error for Proxmox integration failures."""


class ProxmoxAuthenticationError(ProxmoxError):
    """Credentials were rejected or interactive authentication is required."""


class ProxmoxPermissionError(ProxmoxError):
    """The account cannot perform the requested operation."""


class ProxmoxTimeoutError(ProxmoxError):
    """A request exceeded its configured timeout."""


class ProxmoxConnectionError(ProxmoxError):
    """Network or TLS connection failed."""


class ProxmoxResponseError(ProxmoxError):
    """The server returned an unexpected response structure."""


class ProxmoxAPIError(ProxmoxError):
    """An HTTP failure with a safe status code for callers to inspect."""

    def __init__(self, status_code: int):
        self.status_code = status_code
        super().__init__(f"Proxmox API request failed (HTTP {status_code})")
