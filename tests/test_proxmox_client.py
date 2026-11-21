"""Exercise the HTTP boundary with synthetic credentials and no live server."""

import asyncio
from importlib import import_module
from urllib.parse import parse_qs

import httpx
import pytest

from shared.config.proxmox import ProxmoxSettings
from shared.proxmox import ProxmoxClient
from shared.proxmox.errors import (
    ProxmoxAPIError, ProxmoxAuthenticationError, ProxmoxConnectionError,
    ProxmoxPermissionError, ProxmoxResponseError, ProxmoxTimeoutError,
)


@pytest.fixture
def settings(monkeypatch):
    import os
    for key in tuple(os.environ):
        if key.startswith("PROXMOX_"):
            monkeypatch.delenv(key)
    return ProxmoxSettings(
        host="https://proxmox.example.test:8006", node="flux-node5",
        pool="pei-smart-networks", storage="performance", bridge="vmbr0",
        template_id=9000, auth_method="token", token_id="service@pve!test",
        token_secret="synthetic-token-secret", username="service@it",
        password="synthetic-password&=+",
    )


def run_query(settings, handler, method="list_nodes", *args):
    async def run():
        async with ProxmoxClient(settings, transport=httpx.MockTransport(handler)) as client:
            return await getattr(client, method)(*args)
    return asyncio.run(run())


def ticket(number=1):
    return httpx.Response(200, json={"data": {
        "ticket": f"PVE:synthetic-ticket-{number}", "CSRFPreventionToken": f"synthetic-csrf-{number}",
    }})


@pytest.mark.parametrize("method,args,path,data", [
    ("list_nodes", (), "/nodes", [{"node": "flux-node5", "status": "online"}]),
    ("get_node_resources", (), "/nodes/flux-node5/status", {"memory": {"free": 4096}}),
    ("list_vms", (), "/nodes/flux-node5/qemu", [{"vmid": 101, "status": "running"}]),
    ("get_vm_status", (101,), "/nodes/flux-node5/qemu/101/status/current", {"status": "running"}),
    ("list_vms", (), "/nodes/flux-node5/qemu", []),
])
def test_token_queries(settings, method, args, path, data):
    def handler(request):
        assert request.method == "GET"
        assert str(request.url) == "https://proxmox.example.test:8006/api2/json" + path
        assert request.headers["Authorization"] == "PVEAPIToken=service@pve!test=synthetic-token-secret"
        assert "CSRFPreventionToken" not in request.headers
        assert "cookie" not in request.headers
        return httpx.Response(200, json={"data": data})
    assert run_query(settings, handler, method, *args) == data


def test_password_login_reuses_session_and_closes(settings):
    settings.auth_method = "password"
    requests = []
    def handler(request):
        requests.append(request)
        if request.method == "POST":
            assert request.url.path == "/api2/json/access/ticket"
            assert parse_qs(request.content.decode()) == {
                "username": ["service@it"], "password": ["synthetic-password&=+"],
            }
            assert "authorization" not in request.headers
            return ticket()
        assert request.headers["cookie"] == "PVEAuthCookie=PVE:synthetic-ticket-1"
        assert request.headers["CSRFPreventionToken"] == "synthetic-csrf-1"
        return httpx.Response(200, json={"data": []})
    async def run():
        async with ProxmoxClient(settings, transport=httpx.MockTransport(handler)) as client:
            await client.list_nodes()
            await client.list_vms()
            assert "synthetic-ticket" not in repr(client._session)
        assert client._http.is_closed
        assert client._session is None
    asyncio.run(run())
    assert [r.method for r in requests] == ["POST", "GET", "GET"]


def test_concurrent_queries_share_login(settings):
    settings.auth_method = "password"
    logins = 0
    async def handler(request):
        nonlocal logins
        if request.method == "POST":
            logins += 1
            await asyncio.sleep(0)
            return ticket()
        return httpx.Response(200, json={"data": []})
    async def run():
        async with ProxmoxClient(settings, transport=httpx.MockTransport(handler)) as client:
            await asyncio.gather(*(client.list_nodes() for _ in range(5)))
    asyncio.run(run())
    assert logins == 1


def test_session_reauthenticates_before_expiry(settings, monkeypatch):
    settings.auth_method = "password"
    now = [100.0]
    monkeypatch.setattr(import_module("shared.proxmox.client"), "monotonic", lambda: now[0])
    logins = 0
    def handler(request):
        nonlocal logins
        if request.method == "POST":
            logins += 1
            return ticket(logins)
        assert request.headers["cookie"].endswith(str(logins))
        return httpx.Response(200, json={"data": []})
    async def run():
        async with ProxmoxClient(settings, transport=httpx.MockTransport(handler)) as client:
            await client.list_nodes()
            now[0] += 6600
            await client.list_nodes()
    asyncio.run(run())
    assert logins == 2


@pytest.mark.parametrize("always_reject", [False, True])
def test_password_401_retries_once(settings, always_reject):
    settings.auth_method = "password"
    logins = queries = 0
    def handler(request):
        nonlocal logins, queries
        if request.method == "POST":
            logins += 1
            return ticket(logins)
        queries += 1
        if always_reject or queries == 1:
            return httpx.Response(401, text="private server details")
        return httpx.Response(200, json={"data": []})
    if always_reject:
        with pytest.raises(ProxmoxAuthenticationError):
            run_query(settings, handler)
    else:
        assert run_query(settings, handler) == []
    assert (logins, queries) == (2, 2)


@pytest.mark.parametrize("status,error", [
    (401, ProxmoxAuthenticationError), (403, ProxmoxPermissionError),
    (404, ProxmoxAPIError), (429, ProxmoxAPIError), (500, ProxmoxAPIError),
    (302, ProxmoxAPIError),
])
def test_http_errors_are_safe_and_not_retried(settings, status, error):
    calls = []
    def handler(request):
        calls.append(request)
        return httpx.Response(status, text="synthetic-token-secret", headers={"Location": "https://other.test/"})
    with pytest.raises(error) as caught:
        run_query(settings, handler)
    assert "synthetic-token-secret" not in str(caught.value)
    assert len(calls) == 1
    if isinstance(caught.value, ProxmoxAPIError):
        assert caught.value.status_code == status


@pytest.mark.parametrize("http_error,client_error", [
    (httpx.ReadTimeout, ProxmoxTimeoutError),
    (httpx.ConnectTimeout, ProxmoxTimeoutError),
    (httpx.ConnectError, ProxmoxConnectionError),
    (httpx.RemoteProtocolError, ProxmoxConnectionError),
])
def test_transport_errors_are_safe(settings, http_error, client_error):
    def handler(request):
        raise http_error("synthetic-token-secret", request=request)
    with pytest.raises(client_error) as caught:
        run_query(settings, handler)
    assert "synthetic-token-secret" not in str(caught.value)
    assert caught.value.__suppress_context__


@pytest.mark.parametrize("payload", [None, [], {}, {"data": None}, {"data": {}}, {"data": [1]}])
def test_malformed_query_response(settings, payload):
    with pytest.raises(ProxmoxResponseError):
        run_query(settings, lambda request: httpx.Response(200, json=payload))


def test_invalid_json(settings):
    with pytest.raises(ProxmoxResponseError):
        run_query(settings, lambda request: httpx.Response(200, text="not JSON"))


def test_object_shape_is_checked(settings):
    with pytest.raises(ProxmoxResponseError):
        run_query(settings, lambda request: httpx.Response(200, json={"data": []}), "get_node_resources")


@pytest.mark.parametrize("payload,error", [
    ({"NeedTFA": 1}, ProxmoxAuthenticationError),
    ({"ticket": "PVE:tfa!challenge"}, ProxmoxAuthenticationError),
    ({"ticket": "ticket"}, ProxmoxResponseError),
    ({"ticket": "ticket", "CSRFPreventionToken": "bad\r\nheader"}, ProxmoxResponseError),
    ([], ProxmoxResponseError),
])
def test_invalid_login_or_mfa_does_not_send_queries(settings, payload, error):
    settings.auth_method = "password"
    calls = []
    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={"data": payload})
    with pytest.raises(error):
        run_query(settings, handler)
    assert [r.method for r in calls] == ["POST"]


@pytest.mark.parametrize("status", [401, 403])
def test_login_failure_is_not_retried(settings, status):
    settings.auth_method = "password"
    calls = []
    def handler(request):
        calls.append(request)
        return httpx.Response(status)
    with pytest.raises((ProxmoxAuthenticationError, ProxmoxPermissionError)):
        run_query(settings, handler)
    assert len(calls) == 1


@pytest.mark.parametrize("vm_id", [0, -1, True, "101", 1.5])
def test_invalid_vm_id_never_sends_request(settings, vm_id):
    def handler(request):
        pytest.fail("Invalid VM ID must not trigger a request")
    with pytest.raises(ValueError):
        run_query(settings, handler, "get_vm_status", vm_id)


@pytest.mark.parametrize("node", ["..", "a/b", "a b", "a\\b"])
def test_invalid_node_never_sends_request(settings, node):
    settings.node = node
    def handler(request):
        pytest.fail("Invalid node must not trigger a request")
    with pytest.raises(ValueError):
        run_query(settings, handler, "list_vms")


@pytest.mark.parametrize("host", [
    "http://example.test", "https://user:password@example.test",
    "https://example.test/api2/json", "https://example.test/?x=1", "https://example.test/#x",
])
def test_unsafe_or_ambiguous_host_is_rejected(settings, host):
    values = settings.model_dump()
    values["host"] = host
    with pytest.raises(ValueError, match="HTTPS server URL"):
        ProxmoxClient(ProxmoxSettings(**values))


def test_client_uses_tls_timeout_and_disables_redirects(settings, monkeypatch):
    arguments = {}
    def factory(**kwargs):
        arguments.update(kwargs)
        return object()
    monkeypatch.setattr(httpx, "AsyncClient", factory)
    ProxmoxClient(settings)
    assert arguments["verify"] is True
    assert arguments["timeout"] == settings.timeout
    assert arguments["follow_redirects"] is False
    assert arguments["trust_env"] is False


def test_from_env_loads_configuration(tmp_path, settings):
    env = tmp_path / ".env"
    env.write_text("\n".join([
        "PROXMOX_HOST=https://proxmox.example.test:8006",
        "PROXMOX_NODE=node-from-file", "PROXMOX_POOL=pool", "PROXMOX_STORAGE=storage",
        "PROXMOX_BRIDGE=vmbr0", "PROXMOX_TEMPLATE_ID=9000", "PROXMOX_AUTH_METHOD=token",
        "PROXMOX_TOKEN_ID=service@pve!test", "PROXMOX_TOKEN_SECRET=synthetic-token-secret",
    ]))
    def handler(request):
        assert request.url.path == "/api2/json/nodes/node-from-file/status"
        return httpx.Response(200, json={"data": {"status": "online"}})
    async def run():
        async with ProxmoxClient.from_env(env, transport=httpx.MockTransport(handler)) as client:
            assert await client.get_node_resources() == {"status": "online"}
    asyncio.run(run())
