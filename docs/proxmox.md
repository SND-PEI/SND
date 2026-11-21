# Proxmox configuration

The backend and worker share `shared/config/proxmox.py`. This module prepares
configuration. The reusable async client in `shared/proxmox/` consumes it explicitly
to authenticate and query Proxmox. Deployment endpoints remain unimplemented until
the execution flow is integrated. These components do not require the pending
database and Docker changes.

## Local setup

Install `requirements.txt`, then run from the repository root:

```bash
cp .env.example .env
```

Edit `.env` locally. It is ignored by Git. Never commit actual credentials or send
them to the frontend. Prefer a project service account when available.

| Variable | Meaning |
| --- | --- |
| `PROXMOX_HOST` | Server URL with scheme and port, e.g. `https://proxmox.example.org:8006`; no embedded credentials |
| `PROXMOX_NODE` | Proxmox node; current environment: `flux-node5` |
| `PROXMOX_POOL` | Resource pool; current environment: `pei-smart-networks` |
| `PROXMOX_STORAGE` | VM storage; current environment: `performance` |
| `PROXMOX_BRIDGE` | Network bridge, to be confirmed by the administrator |
| `PROXMOX_TEMPLATE_ID` | Positive integer ID of the Ubuntu 24.04 template, to be confirmed |
| `PROXMOX_VERIFY_TLS` | TLS certificate verification, defaults to `true` |
| `PROXMOX_TIMEOUT` | Positive, finite request timeout in seconds, defaults to `30` |
| `PROXMOX_AUTH_METHOD` | Required: `password` or `token` |
| `PROXMOX_USERNAME` | Required for password authentication, in `user@realm` format |
| `PROXMOX_PASSWORD` | Required, nonblank password for password authentication |
| `PROXMOX_TOKEN_ID` | Required for token authentication, in `user@realm!token` format |
| `PROXMOX_TOKEN_SECRET` | Required, nonblank secret for token authentication |

The infrastructure values are examples in `.env.example`, not defaults embedded
in Python. All VMs use the configured base template. The Planner supplies the VM
count, CPU, memory, disk requirements and distribution of network services.

## Loading settings

### ATNoG environment

Follow the [ATNoG tutorial](http://atnog-links.av.it.pt/proxmox.html) for local
infrastructure conventions. Its GUI login uses the IT username without the email
suffix and the realm labelled **IT AD authentication**. Confirm that realm's
technical identifier before setting `PROXMOX_USERNAME=user@realm`; do not assume
the display label or email domain is the identifier.

For later provisioning: use full clones, configure Cloud-Init public SSH keys
before boot, retain DHCP, and obtain addresses through the guest agent. SSH uses
a VM-local account, separate from IT credentials. Confirm the project bridge;
`vmbr0` is only the tutorial's fallback when no project bridge exists.

### Python usage

Environment variables are read on each explicit call:

```python
from shared.config.proxmox import load_proxmox_settings

settings = load_proxmox_settings()
```

To also read a local file, supply its path explicitly:

```python
settings = load_proxmox_settings(env_file=".env")
```

Relative paths are resolved against the process working directory. Use an absolute
path if starting elsewhere. Environment variables override file values. Unrelated
file entries are ignored. A `.env` file is not discovered or loaded automatically.
The checked-in example is deliberately incomplete and cannot authenticate as-is.

Importing the module does not load settings or require credentials. The current API
therefore starts normally without Proxmox configuration. `ProxmoxClient.from_env()`
calls this loader explicitly when the integration needs Proxmox access. Container environment
injection will be added when the Compose setup is integrated.

Passwords and token secrets use `SecretStr` and are excluded from settings repr.
JSON serialization masks them. Only the authentication client should unwrap
them with `get_secret_value()`. Do not log raw settings inputs, request bodies, or
`ValidationError.errors()`/`.json()`, which may include validation input values;
the human-readable validation error hides input values.

This configuration validates formats, not server connectivity, account permissions,
template existence or compatibility with interactive authentication such as MFA.
Confirm these with the administrator before the later VM integration test.

## Tests

```bash
python -m pytest tests/test_proxmox_config.py -q
```

These tests use synthetic credentials and do not contact Proxmox.

## Async API client

Use one client within an async context in the calling backend service or worker;
reuse it for requests on that event loop and close it afterwards:

```python
from shared.proxmox import ProxmoxClient

async def inspect_resources():
    async with ProxmoxClient.from_env(env_file=".env") as client:
        nodes = await client.list_nodes()
        resources = await client.get_node_resources()
        vms = await client.list_vms()
        return nodes, resources, vms
```

Alternatively pass an existing `ProxmoxSettings` object to `ProxmoxClient(settings)`.
Construction does not contact the server; the first query authenticates as needed.
Use an HTTPS server origin without credentials, API path, query or fragment. The
client appends `/api2/json/`. The configured TLS verification and request timeout
are passed to HTTPX. Redirects and environment-derived proxy/netrc configuration
are disabled to keep credential routing explicit. This client uses the existing
HTTPX dependency.

Authentication follows the [official Proxmox API documentation](https://pve.proxmox.com/wiki/Proxmox_VE_API):

- Token mode sends an Authorization header without a login request.
- Password mode obtains a ticket and CSRF token via `/access/ticket`. The ticket
  is sent as a cookie; the CSRF header is retained for the later write integration.
- Password sessions are reused, with a fresh login after 110 minutes (before the
  two-hour ticket lifetime). Concurrent queries share a login lock.
- A read query rejected with HTTP 401 may reauthenticate and retry once. Token
  failures, login requests, permission errors and other failures are not retried.
- Interactive MFA challenges are reported as an authentication error. This client
  does not automate interactive login or bypass MFA.

### Read-only methods and results

| Method | Result |
| --- | --- |
| `list_nodes()` | List of accessible node dictionaries; connectivity check |
| `get_node_resources()` | Status dictionary for the configured node |
| `list_vms()` | List of QEMU VM/template dictionaries on the configured node |
| `get_vm_status(vm_id)` | Current status dictionary for a positive integer VM ID |

The client unwraps the API's `data` envelope and validates the top-level result
shape. Inner Proxmox field names and units are preserved. No derived capacity or
Planner tool schema is invented here; normalization into Resource Manager contracts
belongs to that integration. Empty lists are valid. Visibility is determined by
server permissions: `list_vms()` is not filtered by the configured resource pool.
The pool, template, storage and bridge settings will be used by VM provisioning.

### Errors and credential handling

Catch `ProxmoxError` from `shared.proxmox.errors`, or its specific subclasses:
`ProxmoxAuthenticationError`, `ProxmoxPermissionError`, `ProxmoxTimeoutError`,
`ProxmoxConnectionError`, `ProxmoxResponseError` and `ProxmoxAPIError`.
The last exposes `status_code` for other HTTP failures. Raw server response bodies
and transport exception messages are deliberately not included in these errors.
Do not log HTTP request headers/bodies, private client state or tracebacks with
captured locals: they can contain authentication material.

### Optional live connectivity check

Only run this with an approved account, the correct technical realm identifier,
and network access to the cluster. It authenticates and performs a read query;
it does not create or change any VM. From the repository root, with the virtual
environment active and a completed local `.env`:

```bash
python - <<'PY'
import asyncio
from shared.proxmox import ProxmoxClient
from shared.proxmox.errors import ProxmoxError

async def main():
    try:
        async with ProxmoxClient.from_env(env_file=".env") as client:
            nodes = await client.list_nodes()
            print(f"Connection successful: {len(nodes)} visible nodes")
    except ProxmoxError as error:
        raise SystemExit(str(error)) from None

asyncio.run(main())
PY
```

Automated client tests use `httpx.MockTransport` and synthetic credentials:

```bash
python -m pytest tests/test_proxmox_client.py tests/test_proxmox_config.py -q
```

The client is reusable by backend services and workers but is not automatically
created during FastAPI startup or connected to deployment endpoints in this PR.
VM creation and lifecycle operations are the next branch; endpoint integration
follows orchestration and persistence. Coordinate reuse with Resource Manager
issues #42 and #43; this client does not register Planner tools.
