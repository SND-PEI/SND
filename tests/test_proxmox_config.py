"""Configuration tests do not contact a Proxmox server."""

import os

import pytest
from pydantic import ValidationError

from shared.config.proxmox import load_proxmox_settings


@pytest.fixture(autouse=True)
def isolated_environment(monkeypatch):
    for name in tuple(os.environ):
        if name.startswith("PROXMOX_"):
            monkeypatch.delenv(name)


@pytest.fixture
def configured_environment(monkeypatch):
    values = {
        "HOST": "https://proxmox.example.test:8006",
        "NODE": "test-node", "POOL": "test-pool", "STORAGE": "test-storage",
        "BRIDGE": "vmbr-test", "TEMPLATE_ID": "9000",
        "AUTH_METHOD": "password", "USERNAME": "automation@pve",
        "PASSWORD": "test-password-only",
    }
    for name, value in values.items():
        monkeypatch.setenv(f"PROXMOX_{name}", value)
    return values


def test_token_configuration(configured_environment, monkeypatch):
    monkeypatch.setenv("PROXMOX_AUTH_METHOD", "token")
    monkeypatch.delenv("PROXMOX_USERNAME")
    monkeypatch.delenv("PROXMOX_PASSWORD")
    monkeypatch.setenv("PROXMOX_TOKEN_NAME", "mariosantos@av.it.pt!snd")
    monkeypatch.setenv("PROXMOX_TOKEN_VALUE", "test-token-only")
    settings = load_proxmox_settings()
    assert settings.token_name == "mariosantos@av.it.pt!snd"
    assert settings.token_value.get_secret_value() == "test-token-only"


def test_secrets_are_masked(configured_environment, monkeypatch):
    monkeypatch.setenv("PROXMOX_TOKEN_VALUE", "test-token-only")
    settings = load_proxmox_settings()
    for output in (repr(settings), str(settings), settings.model_dump_json()):
        assert "test-password-only" not in output
        assert "test-token-only" not in output
    monkeypatch.setenv("PROXMOX_USERNAME", "invalid")
    with pytest.raises(ValidationError) as error:
        load_proxmox_settings()
    assert "test-password-only" not in str(error.value)
    assert "test-token-only" not in str(error.value)
