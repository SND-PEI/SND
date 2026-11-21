"""Proxmox settings, loaded only when explicitly requested."""

from pydantic import AnyHttpUrl, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class ProxmoxInfrastructureSettings(BaseSettings):
    """Infrastructure choices supplied by the deployment environment."""

    model_config = SettingsConfigDict(
        env_prefix="PROXMOX_",
        extra="ignore",
        hide_input_in_errors=True,
    )

    host: AnyHttpUrl
    node: str = Field(min_length=1, pattern=r"\S")
    pool: str = Field(min_length=1, pattern=r"\S")
    storage: str = Field(min_length=1, pattern=r"\S")
    bridge: str = Field(min_length=1, pattern=r"\S")
    template_id: int = Field(gt=0)
    verify_tls: bool = True
    timeout: float = Field(default=30.0, gt=0, allow_inf_nan=False)
