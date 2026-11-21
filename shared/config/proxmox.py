"""Proxmox settings, loaded only when explicitly requested."""

from pathlib import Path
from typing import Self

from pydantic import AnyHttpUrl, Field, SecretStr, model_validator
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


class ProxmoxSettings(ProxmoxInfrastructureSettings):
    """Infrastructure and IT account credentials."""

    username: str
    password: SecretStr = Field(repr=False)

    @model_validator(mode="after")
    def validate_authentication(self) -> Self:
        if not self._valid_user(self.username):
            raise ValueError("USERNAME must use user@realm format")
        if not self.password.get_secret_value().strip():
            raise ValueError("PASSWORD must not be blank")
        return self

    @staticmethod
    def _valid_user(value: str) -> bool:
        user, separator, realm = value.partition("@")
        return bool(user and separator and realm) and not any(
            char.isspace() or char in "!@" for char in user + realm
        )


def load_proxmox_settings(env_file: str | Path | None = None) -> ProxmoxSettings:
    """Read environment variables and optionally an explicitly selected .env file.

    Environment variables take precedence. Nothing is loaded at import time.
    """
    return ProxmoxSettings(_env_file=env_file, _env_file_encoding="utf-8")
