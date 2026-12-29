"""Read-only Proxmox plugin: settings, HTTP client and the tool."""
import asyncio
import json
import os
from urllib.parse import parse_qs

import httpx
import pytest
from pydantic import ValidationError

from infrastructure.proxmox import ProxmoxSettings
from infrastructure.proxmox.client import ProxmoxError, ProxmoxSettings, configured_settings, get_node_resources
from shared.config.proxmox import load_proxmox_settings
from shared.models.plugin import PluginMetadata
from worker.planner.plugins import InMemoryPluginRepository, PluginRegistry, ProxmoxPlugin


def metadata(**changes):
    return PluginMetadata(plugin_id="proxmox", name="Proxmox", description="Resources",
                          version="1.0.0", enabled=True, **changes)


def settings():
    return ProxmoxSettings(auth_method="password", pool="test", storage="performance", template_id=1, host="https://example.test:8006", node="default-node",
                           username="test@pve", password="test-secret")


def test_registry_to_real_client_with_mock_http():
    calls = []
    def handle(request):
        calls.append((request.method, request.url.path))
        if request.url.path.endswith('/ticket'):
            return httpx.Response(200, json={"data": {"ticket": "PVE:test-ticket"}})
        assert request.headers['cookie'] == 'PVEAuthCookie=PVE:test-ticket'
        if request.url.path.endswith('/status'):
            return httpx.Response(200, json={"data": {
                "cpu": 0.25, "cpuinfo": {"cpus": 32},
                "memory": {"total": 8*1024**3, "used": 2*1024**3}, "uptime": 123}})
        assert request.url.params['storage'] == 'performance'
        return httpx.Response(200, json={"data": [{"storage": "performance", "type": "lvm",
            "active": 1, "enabled": 1, "shared": 1,
            "total": 100*1024**3, "used": 60*1024**3, "avail": 40*1024**3}]})

    async def check():
        registry = PluginRegistry(
            InMemoryPluginRepository([metadata(config={"node": "flux-node5", "storage": "performance"})]),
            {"proxmox": lambda record: ProxmoxPlugin(record, settings=settings(),
                                                    transport=httpx.MockTransport(handle))})
        await registry.load()
        assert calls == []
        assert [t['name'] for t in registry.list_tools()] == ['proxmox__get_resources']
        with pytest.raises(ValidationError):
            await registry.execute('proxmox__get_resources', {'node': 'other-node'})
        assert calls == []
        result = await registry.execute('proxmox__get_resources', {})
        assert result['node'] == 'flux-node5'
        assert result['cpu_logical_count'] == 32
        assert result['cpu_usage_percent'] == 25
        assert result['memory_total_mib'] == 8192
        assert result['storage']['available_gib'] == 40
        assert isinstance(result['observed_at'], str)
        output = json.dumps(result) + json.dumps(registry.list_tools())
        assert 'test-secret' not in output and 'PVE:test-ticket' not in output
    asyncio.run(check())
    assert calls == [('POST', '/api2/json/access/ticket'),
                     ('GET', '/api2/json/nodes/flux-node5/status'),
                     ('GET', '/api2/json/nodes/flux-node5/storage')]


SHARED_TOKEN_ENV = {'PROXMOX_AUTH_METHOD': 'token', 'PROXMOX_POOL': 'test', 'PROXMOX_STORAGE': 'performance',
                    'PROXMOX_TEMPLATE_ID': '1', 'PROXMOX_HOST': 'https://example.test:8006', 'PROXMOX_NODE': 'flux-node5',
                    'PROXMOX_TOKEN_NAME': 'deployer@pve!snd', 'PROXMOX_TOKEN_VALUE': 'deployer-secret'}


@pytest.fixture
def shared_token(monkeypatch):
    """The Deployer's token in PROXMOX_*; no PLANNER_PROXMOX_* unless a test sets it."""
    for field in ('AUTH_METHOD', 'USERNAME', 'PASSWORD', 'TOKEN_NAME', 'TOKEN_VALUE'):
        monkeypatch.delenv(f'PLANNER_PROXMOX_{field}', raising=False)
    for key, value in SHARED_TOKEN_ENV.items():
        monkeypatch.setenv(key, value)
    return monkeypatch


def test_planner_credentials_replace_the_deployer_token(shared_token):
    from worker.planner.plugins.proxmox import planner_settings
    for key, value in {'PLANNER_PROXMOX_AUTH_METHOD': 'password', 'PLANNER_PROXMOX_USERNAME': 'reader@pve',
                       'PLANNER_PROXMOX_PASSWORD': 'reader-secret'}.items():
        shared_token.setenv(key, value)
    settings = planner_settings()
    assert (settings.auth_method, settings.username) == ('password', 'reader@pve')
    assert settings.password.get_secret_value() == 'reader-secret'
    # Never mixed with the Deployer's token; infrastructure still from PROXMOX_*.
    assert settings.token_name is None and settings.token_value is None
    assert (settings.node, settings.pool, settings.template_id) == ('flux-node5', 'test', 1)


@pytest.mark.parametrize('env', [
    {'PLANNER_PROXMOX_USERNAME': 'reader@pve', 'PLANNER_PROXMOX_PASSWORD': 'x'},  # no auth method
    {'PLANNER_PROXMOX_AUTH_METHOD': 'password', 'PLANNER_PROXMOX_USERNAME': 'reader@pve'},  # no password
    {'PLANNER_PROXMOX_AUTH_METHOD': 'password', 'PLANNER_PROXMOX_USERNAME': 'no-realm',
     'PLANNER_PROXMOX_PASSWORD': 'reader-secret'},
])
def test_incomplete_planner_credentials_fail_without_falling_back(shared_token, env):
    from infrastructure.proxmox import ProxmoxError
    from worker.planner.plugins.proxmox import planner_settings
    for key, value in env.items():
        shared_token.setenv(key, value)
    with pytest.raises(ProxmoxError) as error:
        planner_settings()
    assert 'secret' not in str(error.value)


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


SETTINGS = ProxmoxSettings(auth_method="password", pool="test", storage="performance", template_id=1, host="https://pve.example:8006", node="node5", username="test@pve", password="fake-password")
DATA = {"cpu": 0.25, "cpuinfo": {"cpus": 16}, "memory": {"total": 8 * 1024**3, "used": 2 * 1024**3, "free": 1024**3, "available": 5 * 1024**3}, "uptime": 123}

STORAGE = {"storage": "performance", "type": "lvm", "active": 1, "enabled": 1, "shared": 1, "total": 100 * 1024**3, "used": 60 * 1024**3, "avail": 40 * 1024**3}


def run(handler):
    return asyncio.run(get_node_resources(SETTINGS, transport=httpx.MockTransport(handler)))


def test_ticket_cookie_and_resource_conversion():
    calls = []
    def handler(request):
        calls.append((request.method, request.url.path))
        if len(calls) == 1:
            assert parse_qs(request.content.decode()) == {"username": ["test@pve"], "password": ["fake-password"]}
            return httpx.Response(200, json={"data": {"ticket": "PVE:test-ticket", "CSRFPreventionToken": "unused"}})
        assert request.headers["cookie"] == "PVEAuthCookie=PVE:test-ticket"
        assert "CSRFPreventionToken" not in request.headers
        if request.url.path.endswith("/storage"):
            assert request.url.params["storage"] == "performance"
            return httpx.Response(200, json={"data": [STORAGE]})
        return httpx.Response(200, json={"data": DATA})
    result = run(handler)
    assert calls == [("POST", "/api2/json/access/ticket"), ("GET", "/api2/json/nodes/node5/status"), ("GET", "/api2/json/nodes/node5/storage")]
    assert result.storage.total_gib == 100
    assert result.storage.used_gib == 60
    assert result.storage.available_gib == 40
    assert result.storage.shared is True
    assert result.cpu_logical_count == 16
    assert result.cpu_usage_percent == 25
    assert result.memory_total_mib == 8192
    assert result.memory_used_mib == 2048
    assert result.memory_free_mib == 1024
    assert result.memory_available_mib == 5120
    assert result.uptime_seconds == 123
    assert result.observed_at.tzinfo is not None
    assert "ticket" not in result.model_dump_json()


@pytest.mark.parametrize("stage", ["POST", "GET"])
@pytest.mark.parametrize("code", [401, 403, 500, 302])
def test_http_failures(stage, code):
    calls = []
    def handler(request):
        calls.append(request.method)
        if request.method == stage:
            return httpx.Response(code, text="fake-password PVE:test-ticket")
        return httpx.Response(200, json={"data": {"ticket": "PVE:test-ticket"}})
    with pytest.raises(ProxmoxError) as error:
        run(handler)
    assert "fake-password" not in str(error.value)
    assert "PVE:test-ticket" not in str(error.value)
    if stage == "POST":
        assert calls == ["POST"]


def test_env_tls_default_and_explicit_override(monkeypatch):
    for key, value in {"PROXMOX_AUTH_METHOD": "password", "PROXMOX_POOL": "test", "PROXMOX_STORAGE": "performance", "PROXMOX_TEMPLATE_ID": "1"}.items():
        monkeypatch.setenv(key, value)
    for name, value in {"PROXMOX_HOST": str(SETTINGS.host), "PROXMOX_NODE": SETTINGS.node, "PROXMOX_USERNAME": SETTINGS.username, "PROXMOX_PASSWORD": "fake-password"}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("PROXMOX_VERIFY_TLS", raising=False)
    assert configured_settings().verify_tls is True
    monkeypatch.setenv("PROXMOX_VERIFY_TLS", "false")
    assert configured_settings().verify_tls is False
    monkeypatch.setenv("PROXMOX_VERIFY_TLS", "typo")
    with pytest.raises(ProxmoxError):
        configured_settings()


def test_shared_token_authentication_is_read_only():
    settings = ProxmoxSettings(host='https://pve.example:8006', node='node5',
        pool='test', storage='performance', template_id=1, auth_method='token',
        token_name='user@pve!planner', token_value='fake-token')
    calls=[]
    def handler(request):
        calls.append(request)
        assert request.method == 'GET'
        assert request.headers['authorization'] == 'PVEAPIToken=user@pve!planner=fake-token'
        assert 'cookie' not in request.headers
        return httpx.Response(200,json={'data': [STORAGE] if request.url.path.endswith('/storage') else DATA})
    result=asyncio.run(get_node_resources(settings,transport=httpx.MockTransport(handler)))
    assert result.node=='node5'
    assert len(calls)==2
    assert 'fake-token' not in result.model_dump_json()
