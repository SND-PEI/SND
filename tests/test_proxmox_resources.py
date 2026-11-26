from infrastructure.proxmox.client import configured_settings
import asyncio
from copy import deepcopy
from urllib.parse import parse_qs

import httpx
import pytest

from infrastructure.proxmox.client import ProxmoxError, ProxmoxSettings, get_node_resources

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


def status_handler(data):
    def handler(request):
        if request.method == "POST":
            return httpx.Response(200, json={"data": {"ticket": "PVE:test-ticket"}})
        if request.url.path.endswith("/storage"):
            return httpx.Response(200, json={"data": [STORAGE]})
        return httpx.Response(200, json={"data": data})
    return handler


def test_optional_metrics_are_not_invented():
    data = deepcopy(DATA)
    del data["uptime"]
    del data["memory"]["available"]
    del data["memory"]["free"]
    result = run(status_handler(data))
    assert result.uptime_seconds is None
    assert result.memory_available_mib is None
    assert result.memory_free_mib is None


@pytest.mark.parametrize("cpu", [-1, 1.01, "bad", True])
def test_invalid_cpu(cpu):
    data = deepcopy(DATA)
    data["cpu"] = cpu
    with pytest.raises(ProxmoxError):
        run(status_handler(data))


@pytest.mark.parametrize("value", [-1, 100 * 1024**3, "bad"])
def test_invalid_memory(value):
    data = deepcopy(DATA)
    data["memory"]["used"] = value
    with pytest.raises(ProxmoxError):
        run(status_handler(data))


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


@pytest.mark.parametrize("error_type", [httpx.ConnectError, httpx.ReadTimeout])
def test_network_failure(error_type):
    def handler(request):
        raise error_type("sensitive details", request=request)
    with pytest.raises(ProxmoxError) as error:
        run(handler)
    assert "sensitive" not in str(error.value)


@pytest.mark.parametrize("payload", [{}, {"data": []}, {"data": {}}, {"data": {"ticket": "PVE:tfa!challenge"}}])
def test_bad_auth_payload(payload):
    def handler(request):
        assert request.method == "POST"
        return httpx.Response(200, json=payload)
    with pytest.raises(ProxmoxError):
        run(handler)


def test_invalid_json():
    with pytest.raises(ProxmoxError):
        run(lambda request: httpx.Response(200, text="not JSON"))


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


@pytest.mark.parametrize("payload", [[], {}, [STORAGE, STORAGE], [{**STORAGE, "storage": "other"}], [{**STORAGE, "avail": -1}], [{**STORAGE, "used": 101 * 1024**3}], [{**STORAGE, "total": None}], [{**STORAGE, "active": "false"}]])
def test_invalid_or_inaccessible_storage(payload):
    def handler(request):
        if request.url.path.endswith('/storage'):
            return httpx.Response(200, json={"data": payload})
        return status_handler(DATA)(request)
    with pytest.raises(ProxmoxError):
        run(handler)


@pytest.mark.parametrize("failure", [401, 403, 500, "timeout", "network", "json"])
def test_storage_failure_does_not_return_partial_success(failure):
    def handler(request):
        if request.url.path.endswith('/storage'):
            if failure == "timeout":
                raise httpx.ReadTimeout("secret", request=request)
            if failure == "network":
                raise httpx.ConnectError("secret", request=request)
            if failure == "json":
                return httpx.Response(200, text="secret")
            return httpx.Response(failure, text="secret")
        return status_handler(DATA)(request)
    with pytest.raises(ProxmoxError) as error:
        run(handler)
    assert "secret" not in str(error.value)


def test_inactive_storage_keeps_missing_capacity_unknown():
    def handler(request):
        if request.url.path.endswith('/storage'):
            return httpx.Response(200, json={"data": [{"storage": "performance", "type": "lvm", "active": 0, "enabled": 0}]})
        return status_handler(DATA)(request)
    result = run(handler)
    assert result.storage.active is False
    assert result.storage.enabled is False
    assert result.storage.available_gib is None
    assert result.storage.shared is None


def test_configured_storage_is_used(monkeypatch):
    settings = SETTINGS.model_copy(update={"storage": "another-storage"})
    def handler(request):
        if request.url.path.endswith('/storage'):
            assert request.url.params["storage"] == "another-storage"
            return httpx.Response(200, json={"data": [{**STORAGE, "storage": "another-storage"}]})
        return status_handler(DATA)(request)
    result = asyncio.run(get_node_resources(settings, transport=httpx.MockTransport(handler)))
    assert result.storage.name == "another-storage"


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
