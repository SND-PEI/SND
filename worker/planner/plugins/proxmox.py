from infrastructure.proxmox.client import configured_settings
"""Adaptador de leitura entre o Registry e o cliente Proxmox existente."""
import httpx
from pydantic import BaseModel, ConfigDict, Field

from infrastructure.proxmox import ProxmoxSettings, get_node_resources
from shared.models.plugin import PluginMetadata
from .contracts import PluginTool


class ProxmoxPluginConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    node: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9.-]*$")
    storage: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]*$")


class ResourceArguments(BaseModel):
    # O Planner consulta o alvo configurado; não escolhe endpoints ou credenciais.
    model_config = ConfigDict(extra="forbid")


class ProxmoxPlugin:
    plugin_id = "proxmox"
    version = "1.0.0"

    def __init__(
        self, metadata: PluginMetadata, *, settings: ProxmoxSettings | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        config = ProxmoxPluginConfig.model_validate(metadata.config)
        environment = settings if settings is not None else configured_settings()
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
