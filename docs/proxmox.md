# Proxmox configuration

`shared/config/proxmox.py` provides settings for the backend and worker.
It loads and validates configuration; the calling code handles Proxmox requests.

## Setup

Install `requirements.txt`, then copy the example from the repository root:

```bash
cp .env.example .env
```

Fill in the local `.env`. It is ignored by Git; never commit credentials.

| Variable | Value |
| --- | --- |
| `PROXMOX_HOST` | Server URL, e.g. `https://proxmox.example.org:8006` |
| `PROXMOX_NODE` | `flux-node5` |
| `PROXMOX_POOL` | `pei-smart-networks` |
| `PROXMOX_STORAGE` | `performance` |
| `PROXMOX_TEMPLATE_ID` | `136` (`snd-template-v2`) |
| `PROXMOX_BRIDGE` | Optional override; blank means preserve the template bridge (`vmbr9`) |
| `PROXMOX_VERIFY_TLS` | `true` by default |
| `PROXMOX_CA_FILE` | Optional path to the cluster CA certificate |
| `PROXMOX_TIMEOUT` | Request timeout in seconds; default `30` |

Keep TLS verification enabled. Set `PROXMOX_CA_FILE` to trust the cluster CA.
Blank or omitted means use the caller's default trust store. The path must be
accessible inside the process/container that connects to Proxmox. The caller
must use this CA when creating its TLS context; loading settings alone does not
change certificate verification. The loader does not open or validate the file.

A blank bridge loads as `None`. The provisioning code must then leave the
cloned VM's network configuration unchanged.

## Authentication

For an IT account:

```dotenv
PROXMOX_AUTH_METHOD=password
PROXMOX_USERNAME=your-user@your-realm
PROXMOX_PASSWORD=your-password
```

Confirm the technical identifier of the realm labelled **IT AD authentication**.
See the [ATNoG tutorial](http://atnog-links.av.it.pt/proxmox.html).

For the worker's API token:

```dotenv
PROXMOX_AUTH_METHOD=token
PROXMOX_TOKEN_NAME=mariosantos@av.it.pt!snd
PROXMOX_TOKEN_VALUE=your-token-secret
```

Only credentials for the selected method are required. Passwords and token values
are masked in normal settings representations. Do not log raw inputs or structured
validation errors, which may contain credentials.

## Load settings

```python
from shared.config.proxmox import load_proxmox_settings

settings = load_proxmox_settings(env_file=".env")
```

Environment variables override the file. Omit `env_file` to use only environment
variables. Relative paths use the process working directory. Settings are loaded
only when requested, so importing the module does not require credentials.

The caller reads `settings.ca_file`, `settings.bridge`, `settings.token_name`
and `settings.token_value` alongside the other fields. Secret values are accessed
with `get_secret_value()` only when needed for authentication.

## Tests

```bash
python -m pytest tests/test_proxmox_config.py -q
```

Tests use synthetic values and do not contact Proxmox.
