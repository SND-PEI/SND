"""Configuration tests do not contact a Proxmox server."""

import os
import subprocess
import sys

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


def test_password_configuration(configured_environment):
    settings = load_proxmox_settings()
    assert settings.node == "test-node"
    assert settings.template_id == 9000
    assert settings.verify_tls is True
    assert settings.timeout == 30
    assert settings.password.get_secret_value() == "test-password-only"


def test_token_configuration(configured_environment, monkeypatch):
    monkeypatch.setenv("PROXMOX_AUTH_METHOD", "token")
    monkeypatch.delenv("PROXMOX_USERNAME")
    monkeypatch.delenv("PROXMOX_PASSWORD")
    monkeypatch.setenv("PROXMOX_TOKEN_NAME", "mariosantos@av.it.pt!snd")
    monkeypatch.setenv("PROXMOX_TOKEN_VALUE", "test-token-only")
    settings = load_proxmox_settings()
    assert settings.token_name == "mariosantos@av.it.pt!snd"
    assert settings.token_value.get_secret_value() == "test-token-only"


@pytest.mark.parametrize("field,value", [
    ("HOST", "not-a-url"), ("NODE", " "), ("POOL", ""),
    ("STORAGE", ""), ("TEMPLATE_ID", "0"),
    ("TEMPLATE_ID", "-1"), ("TEMPLATE_ID", "1.5"),
    ("TIMEOUT", "0"), ("TIMEOUT", "nan"),
    ("AUTH_METHOD", "unknown"), ("USERNAME", "user"),
    ("USERNAME", "user@"), ("PASSWORD", " "),
])
def test_invalid_configuration(configured_environment, monkeypatch, field, value):
    monkeypatch.setenv(f"PROXMOX_{field}", value)
    with pytest.raises(ValidationError):
        load_proxmox_settings()


@pytest.mark.parametrize("field", ["HOST", "NODE", "POOL", "STORAGE", "TEMPLATE_ID", "AUTH_METHOD", "USERNAME", "PASSWORD"])
def test_missing_required_setting(configured_environment, monkeypatch, field):
    monkeypatch.delenv(f"PROXMOX_{field}")
    with pytest.raises(ValidationError):
        load_proxmox_settings()


@pytest.mark.parametrize("token_name,secret", [
    ("", "secret"), ("user@pve", "secret"), ("user@pve!", "secret"),
    ("user@pve!token", ""), ("user@pve!token", " "),
])
def test_invalid_token(configured_environment, monkeypatch, token_name, secret):
    monkeypatch.setenv("PROXMOX_AUTH_METHOD", "token")
    monkeypatch.setenv("PROXMOX_TOKEN_NAME", token_name)
    monkeypatch.setenv("PROXMOX_TOKEN_VALUE", secret)
    with pytest.raises(ValidationError):
        load_proxmox_settings()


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


def test_explicit_env_file_and_environment_priority(tmp_path, monkeypatch, configured_environment):
    env_file = tmp_path / ".env"
    env_file.write_text("\n".join(f"PROXMOX_{key}={value}" for key, value in configured_environment.items()) + "\nUNRELATED_SETTING=ignored\n", encoding="utf-8")
    for key in configured_environment:
        monkeypatch.delenv(f"PROXMOX_{key}")
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ValidationError):
        load_proxmox_settings()
    monkeypatch.setenv("PROXMOX_NODE", "override-node")
    settings = load_proxmox_settings(env_file)
    assert settings.node == "override-node"
    assert settings.template_id == 9000


def test_api_import_and_health_without_proxmox_credentials():
    environment = dict(os.environ, PYTHONPATH=os.pathsep.join([".", "backend"]))
    subprocess.run([
        sys.executable, "-c",
        "from shared.config.proxmox import load_proxmox_settings; "
        "from app.main import app, health_check; "
        "assert health_check() == {'status': 'ok'}; assert app.openapi()",
    ], env=environment, check=True, capture_output=True, text=True, timeout=30)


@pytest.mark.parametrize("value", [None, "", "   "])
def test_optional_ca_file(configured_environment, monkeypatch, value):
    if value is not None:
        monkeypatch.setenv("PROXMOX_CA_FILE", value)
    settings = load_proxmox_settings()
    assert settings.ca_file is None
    assert settings.verify_tls is True


def test_ca_file_path(configured_environment, monkeypatch, tmp_path):
    path = tmp_path / "cluster-ca.pem"
    monkeypatch.setenv("PROXMOX_CA_FILE", str(path))
    settings = load_proxmox_settings()
    assert settings.ca_file == path
    assert settings.verify_tls is True


@pytest.mark.parametrize("value", [None, "", "   "])
def test_bridge_can_inherit_template(configured_environment, monkeypatch, value):
    monkeypatch.delenv("PROXMOX_BRIDGE")
    if value is not None:
        monkeypatch.setenv("PROXMOX_BRIDGE", value)
    assert load_proxmox_settings().bridge is None


def test_explicit_bridge_override(configured_environment):
    assert load_proxmox_settings().bridge == "vmbr-test"
