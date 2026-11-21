# Proxmox configuration

The backend and worker share `shared/config/proxmox.py`. This module prepares
configuration only: it does not log in, contact Proxmox or create VMs. Deployment
endpoints remain unimplemented until the client and execution flow are integrated.
It is independent of the pending database and Docker changes.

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
therefore starts normally without Proxmox configuration. A future integration must
call this loader explicitly when it needs Proxmox access. Container environment
injection will be added when the Compose setup is integrated.

Passwords and token secrets use `SecretStr` and are excluded from settings repr.
JSON serialization masks them. Only the future authentication client should unwrap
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
