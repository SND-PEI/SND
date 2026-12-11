"""Worker settings that aren't Proxmox's, from the same git-ignored .env (environment variables win)."""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_FILE = Path(__file__).parents[2] / ".env"


class WorkerSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILE, extra="ignore")

    # Private key the worker logs in to SND VMs with (create_vm adds its .pub to each VM). Empty = ssh's default key.
    snd_ssh_key: str | None = None


def ssh_key() -> str | None:
    return WorkerSettings().snd_ssh_key or None
