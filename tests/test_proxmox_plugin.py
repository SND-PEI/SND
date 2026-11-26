from infrastructure.proxmox.client import configured_settings
import asyncio
import json

import httpx
import pytest
from pydantic import ValidationError

from infrastructure.proxmox import ProxmoxSettings
from shared.models.plugin import PluginMetadata
from worker.planner.plugins import (
    InMemoryPluginRepository, PluginRegistry, ProxmoxPlugin, RegistryError, create_registry,
)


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


@pytest.mark.parametrize('config', [{'password': 'forbidden'}, {'url': 'https://other.test'},
                                   {'node': '../other'}, {'storage': ''}])
def test_invalid_config_rejected(config):
    with pytest.raises(ValidationError):
        ProxmoxPlugin(metadata(config=config), settings=settings())


def test_bootstrap_uses_environment_and_does_not_connect_on_load(monkeypatch):
    for key, value in {'PROXMOX_AUTH_METHOD':'password', 'PROXMOX_POOL':'test', 'PROXMOX_STORAGE':'performance', 'PROXMOX_TEMPLATE_ID':'1', 'PROXMOX_HOST': 'https://example.test:8006', 'PROXMOX_NODE': 'flux-node5',
                       'PROXMOX_USERNAME': 'test@pve', 'PROXMOX_PASSWORD': 'test-secret'}.items():
        monkeypatch.setenv(key, value)
    registry = create_registry(InMemoryPluginRepository([metadata()]))
    asyncio.run(registry.load())
    assert registry.list_tools()[0]['read_only'] is True


def test_http_failure_is_sanitized_through_registry():
    async def check():
        registry = PluginRegistry(InMemoryPluginRepository([metadata()]), {
            'proxmox': lambda record: ProxmoxPlugin(record, settings=settings(), transport=
                httpx.MockTransport(lambda r: httpx.Response(401, text='test-secret')))})
        await registry.load()
        with pytest.raises(RegistryError, match='Tool execution failed') as error:
            await registry.execute('proxmox__get_resources', {})
        assert 'test-secret' not in str(error.value)
    asyncio.run(check())
