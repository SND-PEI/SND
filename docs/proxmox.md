# Proxmox

The shared client authenticates and reads resources from Proxmox. VM creation and
connection to deployment endpoints will be implemented in later branches.

## Setup

Install `requirements.txt`, then run from the repository root:

```bash
cp .env.example .env
```

Fill in `.env` with the server and project settings:

| Variable | Value |
| --- | --- |
| `PROXMOX_HOST` | HTTPS server URL, e.g. `https://proxmox.example.org:8006`, without `/api2/json` |
| `PROXMOX_NODE` | `flux-node5` |
| `PROXMOX_POOL` | `pei-smart-networks` |
| `PROXMOX_STORAGE` | `performance` |
| `PROXMOX_BRIDGE` | Confirm the project bridge |
| `PROXMOX_TEMPLATE_ID` | Confirm the numeric VM template ID |
| `PROXMOX_VERIFY_TLS` | `true` by default |
| `PROXMOX_TIMEOUT` | Request timeout in seconds; default: `30` |

These infrastructure values are configurable. Keep credentials in your local
`.env`, which is ignored by Git. Do not log or commit them.

## Login with credentials

Set:

```dotenv
PROXMOX_AUTH_METHOD=password
PROXMOX_USERNAME=your-user@your-realm
PROXMOX_PASSWORD=your-password
```

Use your IT username and password. Confirm the technical identifier of the realm
labelled **IT AD authentication**; it is not necessarily the email domain.
See the [ATNoG tutorial](http://atnog-links.av.it.pt/proxmox.html).

**You provide credentials, not a ticket.** After login, Proxmox returns a temporary
session ticket and a CSRF token. The client stores them in `_Session`, uses them
for subsequent requests and logs in again when needed. No manual ticket setup is
required. Interactive MFA is not supported.

API token authentication is also available: set `PROXMOX_AUTH_METHOD=token`,
`PROXMOX_TOKEN_ID=user@realm!token` and `PROXMOX_TOKEN_SECRET` instead.

## Use the client

```python
from shared.proxmox import ProxmoxClient

async def inspect_resources():
    async with ProxmoxClient.from_env(env_file=".env") as client:
        return await client.get_node_resources()
```

The `.env` path is explicit and relative to the working directory. Environment
variables override the file. Omit `env_file` to use only environment variables.
The first query authenticates; importing the client does not connect to Proxmox.

| Method | Returns |
| --- | --- |
| `list_nodes()` | Accessible nodes |
| `get_node_resources()` | Resources/status of the configured node |
| `list_vms()` | QEMU VMs and templates on that node |
| `get_vm_status(vm_id)` | Current status of one VM |

Results retain Proxmox field names and units. VM lists follow account permissions
and are not filtered by pool. Catch `ProxmoxError` from `shared.proxmox.errors`
for authentication, permissions, connection, timeout or response failures.

## Tests

Automated tests use simulated responses and need no Proxmox credentials:

```bash
python -m pytest tests/test_proxmox_client.py tests/test_proxmox_config.py -q
```

To check a real connection, complete `.env` and run from the repository root
with the virtual environment active. This only lists nodes; it does not create VMs.

```bash
python - <<'PYTHON'
import asyncio
from shared.proxmox import ProxmoxClient
from shared.proxmox.errors import ProxmoxError

async def main():
    try:
        async with ProxmoxClient.from_env(env_file=".env") as client:
            nodes = await client.list_nodes()
            print(f"Connected: {len(nodes)} visible nodes")
    except ProxmoxError as error:
        raise SystemExit(str(error)) from None

asyncio.run(main())
PYTHON
```
