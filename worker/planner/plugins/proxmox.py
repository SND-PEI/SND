"""Read-only adapter between the Registry and the existing Proxmox client."""
import os

import httpx
from pydantic import BaseModel, ConfigDict, Field

from infrastructure.proxmox import ProxmoxError, ProxmoxSettings, get_node_resources
from infrastructure.proxmox.client import configured_settings
from shared.models.plugin import PluginMetadata
from .contracts import PluginTool

# Credentials the Planner may use instead of the shared PROXMOX_* ones (e.g. a read-only account
# while the Deployment Worker keeps a token that can create VMs). Host, node, pool, TLS: still PROXMOX_*.
PLANNER_PREFIX = "PLANNER_PROXMOX_"
CREDENTIAL_FIELDS = ("auth_method", "username", "password", "token_name", "token_value")


def planner_settings() -> ProxmoxSettings:
    """Shared PROXMOX_* settings, with the credentials from PLANNER_PROXMOX_* when any is set."""
    shared = configured_settings()
    overrides = {field: value for field in CREDENTIAL_FIELDS
                 if (value := os.environ.get(f"{PLANNER_PREFIX}{field.upper()}", "").strip())}
    if not overrides:
        return shared
    if "auth_method" not in overrides:
        raise ProxmoxError(f"{PLANNER_PREFIX}AUTH_METHOD is required when other {PLANNER_PREFIX}* are set.")
    # Every shared credential is replaced, explicitly None if not given: the Planner must never fall
    # back to the Deployer's token (BaseSettings would read missing fields from PROXMOX_* again).
    infrastructure = shared.model_dump(exclude=set(CREDENTIAL_FIELDS))
    credentials = {field: overrides.get(field) for field in CREDENTIAL_FIELDS}
    try:
        return ProxmoxSettings.model_validate({**infrastructure, **credentials})
    except ValueError:
        raise ProxmoxError(f"Missing or invalid {PLANNER_PREFIX}* configuration.") from None


class ProxmoxPluginConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    node: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9.-]*$")
    storage: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]*$")


class ResourceArguments(BaseModel):
    # The Planner reads the configured target; it doesn't choose endpoints or credentials.
    model_config = ConfigDict(extra="forbid")


class ProxmoxPlugin:
    plugin_id = "proxmox"
    version = "1.0.0"

    def __init__(
        self, metadata: PluginMetadata, *, settings: ProxmoxSettings | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        config = ProxmoxPluginConfig.model_validate(metadata.config)
        environment = settings if settings is not None else planner_settings()
        self._settings = ProxmoxSettings.model_validate({
            **environment.model_dump(), **config.model_dump(exclude_none=True),
        })
        self._transport = transport

    def get_tools(self) -> list[PluginTool]:
        return [PluginTool(
            name="get_resources",
            description=(
                "Read observed CPU, RAM and VM storage usage for the configured Proxmox node. "
                "CPU count is logical CPUs, usage is percent, RAM is MiB and storage is GiB. "
                "These observations do not account for SND reservations or guarantee schedulable capacity."
            ),
            input_model=ResourceArguments,
            handler=self.get_resources,
            read_only=True,
        )]

    async def get_resources(self, arguments: ResourceArguments) -> dict:
        resources = await get_node_resources(self._settings, transport=self._transport)
        return resources.model_dump(mode="json")
