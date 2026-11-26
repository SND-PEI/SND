"""Consulta de recursos observados, sem reservas ou operações sobre VMs."""
import os
from datetime import datetime, timezone
from typing import Annotated
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError, field_validator


NonNegativeInt = Annotated[int, Field(strict=True, ge=0)]


class ProxmoxError(RuntimeError):
    """Erro público sem credenciais, tickets ou corpo da resposta."""


class ProxmoxAuthenticationError(ProxmoxError):
    pass


class ProxmoxSettings(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    url: str
    node: Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9.-]*$")]
    storage: Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]*$")] = "performance"
    username: Annotated[str, Field(min_length=1)]
    password: SecretStr
    verify_tls: bool = True
    timeout_seconds: Annotated[float, Field(gt=0, le=120)] = 10

    @field_validator("url")
    @classmethod
    def validate_url(cls, value: str) -> str:
        parts = urlsplit(value)
        if (parts.scheme != "https" or not parts.hostname or parts.username
                or parts.password or parts.query or parts.fragment or parts.path not in ("", "/")):
            raise ValueError("PVE_URL must be an HTTPS server URL without credentials or path.")
        return value.rstrip("/")

    @field_validator("password")
    @classmethod
    def nonempty_password(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value():
            raise ValueError("Password cannot be empty.")
        return value

    @classmethod
    def from_env(cls) -> "ProxmoxSettings":
        verify = os.getenv("PVE_VERIFY_TLS", "true").lower()
        if verify not in ("true", "false"):
            raise ProxmoxError("PVE_VERIFY_TLS must be true or false.")
        try:
            return cls(
                url=os.environ["PVE_URL"], node=os.environ["PVE_NODE"],
                storage=os.getenv("PVE_STORAGE", "performance"),
                username=os.environ["PVE_USER"], password=os.environ["PVE_PASSWORD"],
                verify_tls=verify == "true",
                timeout_seconds=os.getenv("PVE_TIMEOUT_SECONDS", "10"),
            )
        except (KeyError, ValueError):
            raise ProxmoxError("Missing or invalid Proxmox environment configuration.") from None


class StorageResources(BaseModel):
    """Storage visível no nó; pode ser partilhado com outros nós/projetos."""
    model_config = ConfigDict(frozen=True)

    name: str
    type: str
    active: bool
    enabled: bool
    shared: bool | None
    total_gib: float | None
    used_gib: float | None
    available_gib: float | None


class NodeResources(BaseModel):
    """Uma observação atual; não representa capacidade reservável pelo SND."""
    model_config = ConfigDict(frozen=True)

    node: str
    observed_at: datetime
    cpu_logical_count: int
    cpu_usage_percent: float
    memory_total_mib: float
    memory_used_mib: float
    memory_free_mib: float | None
    memory_available_mib: float | None
    uptime_seconds: int | None
    storage: StorageResources


class _CpuInfo(BaseModel):
    cpus: Annotated[int, Field(strict=True, ge=1)]


class _Memory(BaseModel):
    total: Annotated[int, Field(strict=True, gt=0)]
    used: NonNegativeInt
    free: NonNegativeInt | None = None
    available: NonNegativeInt | None = None


class _Status(BaseModel):
    cpu: Annotated[float, Field(strict=True, ge=0, le=1)]
    cpuinfo: _CpuInfo
    memory: _Memory
    uptime: NonNegativeInt | None = None


ApiFlag = bool | Annotated[int, Field(strict=True, ge=0, le=1)]


class _Storage(BaseModel):
    model_config = ConfigDict(strict=True)
    storage: str
    type: str
    active: ApiFlag
    enabled: ApiFlag
    shared: ApiFlag | None = None
    total: NonNegativeInt | None = None
    used: NonNegativeInt | None = None
    avail: NonNegativeInt | None = None


def _response_data(
    response: httpx.Response, *, authentication: bool = False, expect_list: bool = False,
) -> dict | list:
    if response.status_code == 401 or (authentication and response.status_code == 403):
        raise ProxmoxAuthenticationError("Proxmox authentication failed or ticket expired.")
    if response.status_code == 403:
        raise ProxmoxError("Proxmox account lacks permission to read the requested resource.")
    if not 200 <= response.status_code < 300:
        raise ProxmoxError(f"Proxmox request failed (HTTP {response.status_code}).")
    try:
        payload = response.json()
        if not isinstance(payload, dict) or not isinstance(payload.get("data"), list if expect_list else dict):
            raise ValueError
        return payload["data"]
    except ValueError:
        raise ProxmoxError("Unexpected Proxmox response format.") from None


async def get_node_resources(
    settings: ProxmoxSettings, *, transport: httpx.AsyncBaseTransport | None = None,
) -> NodeResources:
    """Uma autenticação, duas consultas: nó e storage. Sem reservas ou escritas."""
    try:
        async with httpx.AsyncClient(
            base_url=settings.url, verify=settings.verify_tls,
            timeout=settings.timeout_seconds, follow_redirects=False, transport=transport,
        ) as client:
            response = await client.post("/api2/json/access/ticket", data={
                "username": settings.username,
                "password": settings.password.get_secret_value(),
            })
            auth = _response_data(response, authentication=True)
            ticket = auth.get("ticket")
            if (not isinstance(ticket, str) or not ticket.startswith("PVE:")
                    or ticket.startswith("PVE:tfa!") or auth.get("NeedTFA")):
                raise ProxmoxAuthenticationError("Expected a complete password-authenticated Proxmox ticket.")
            # Uma sessão nova por consulta: o ticket nunca é persistido ou devolvido.
            client.cookies.set("PVEAuthCookie", ticket)
            response = await client.get(f"/api2/json/nodes/{settings.node}/status")
            data = _response_data(response)
            response = await client.get(
                f"/api2/json/nodes/{settings.node}/storage",
                params={"storage": settings.storage},
            )
            storage_data = _response_data(response, expect_list=True)
    except httpx.TimeoutException:
        raise ProxmoxError("Proxmox request timed out.") from None
    except httpx.RequestError:
        raise ProxmoxError("Could not connect to Proxmox; check VPN, address and TLS configuration.") from None

    try:
        status = _Status.model_validate(data)
        memory = status.memory
        if any(value is not None and value > memory.total for value in (memory.used, memory.free, memory.available)):
            raise ValueError
    except (ValidationError, ValueError):
        raise ProxmoxError("Proxmox returned invalid node resource values.") from None

    # A API pode devolver [] quando o utilizador não tem visibilidade do storage.
    matches = [item for item in storage_data if isinstance(item, dict) and item.get("storage") == settings.storage]
    if len(matches) != 1:
        raise ProxmoxError("Configured storage is missing, inaccessible or ambiguous.")
    try:
        storage = _Storage.model_validate(matches[0])
        values = (storage.total, storage.used, storage.avail)
        if storage.active and storage.enabled and any(value is None for value in values):
            raise ValueError
        if storage.total is not None and any(value is not None and value > storage.total for value in (storage.used, storage.avail)):
            raise ValueError
    except ValueError:
        raise ProxmoxError("Proxmox returned invalid storage resource values.") from None

    mib = 1024 ** 2
    return NodeResources(
        node=settings.node, observed_at=datetime.now(timezone.utc),
        cpu_logical_count=status.cpuinfo.cpus, cpu_usage_percent=status.cpu * 100,
        memory_total_mib=memory.total / mib, memory_used_mib=memory.used / mib,
        memory_free_mib=memory.free / mib if memory.free is not None else None,
        memory_available_mib=memory.available / mib if memory.available is not None else None,
        uptime_seconds=status.uptime,
        storage=StorageResources(
            name=storage.storage, type=storage.type,
            active=bool(storage.active), enabled=bool(storage.enabled),
            shared=bool(storage.shared) if storage.shared is not None else None,
            total_gib=storage.total / 1024**3 if storage.total is not None else None,
            used_gib=storage.used / 1024**3 if storage.used is not None else None,
            available_gib=storage.avail / 1024**3 if storage.avail is not None else None,
        ),
    )
