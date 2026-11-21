"""Proxmox settings, loaded only when explicitly requested."""

from pathlib import Path
from typing import Literal, Self

from pydantic import AnyHttpUrl, Field, SecretStr, field_validator, model_validator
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
    bridge: str | None = Field(default=None, min_length=1, pattern=r"\S")
    template_id: int = Field(gt=0)
    ca_file: Path | None = None
    verify_tls: bool = True
    timeout: float = Field(default=30.0, gt=0, allow_inf_nan=False)


    @field_validator("bridge", "ca_file", mode="before")
    @classmethod
    def empty_optional_setting(cls, value):
        return None if isinstance(value, str) and not value.strip() else value


class ProxmoxSettings(ProxmoxInfrastructureSettings):
    """Infrastructure and credentials for the selected authentication method."""

    auth_method: Literal["password", "token"]
    username: str | None = None
    password: SecretStr | None = Field(default=None, repr=False)
    token_name: str | None = None
    token_value: SecretStr | None = Field(default=None, repr=False)

    @model_validator(mode="after")
    def validate_authentication(self) -> Self:
        if self.auth_method == "password":
            if not self.username or not self._valid_user(self.username):
                raise ValueError("Password authentication requires USERNAME in user@realm format")
            if self.password is None or not self.password.get_secret_value().strip():
                raise ValueError("Password authentication requires PASSWORD")
        else:
            user, separator, token = (self.token_name or "").partition("!")
            if not separator or not self._valid_user(user) or not token or any(
                char.isspace() or char == "!" for char in token
            ):
                raise ValueError("Token authentication requires TOKEN_NAME in user@realm!token format")
            if self.token_value is None or not self.token_value.get_secret_value().strip():
                raise ValueError("Token authentication requires TOKEN_VALUE")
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
