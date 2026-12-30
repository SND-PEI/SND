# Observed Proxmox resources

`client.py` provides `ProxmoxSettings`, `StorageResources`, `NodeResources` and the async function
`get_node_resources(settings)`. It uses httpx and Pydantic, already used in the project.
The module is independent of the agent and can be called by the Resource Manager
or by a plugin. It does not create/reserve VMs or compute schedulable capacity.

## Configuration and manual request

Install the dependencies from the root: `python -m pip install -r requirements.txt`.
Add to the local `.env`, without deleting other variables:

```dotenv
PROXMOX_HOST=https://flux-node1.av.it.pt:8006
PROXMOX_NODE=flux-node5
PROXMOX_POOL=pei-smart-networks
PROXMOX_STORAGE=performance
PROXMOX_TEMPLATE_ID=136
PROXMOX_AUTH_METHOD=token
PROXMOX_TOKEN_NAME=user@realm!planner
PROXMOX_TOKEN_VALUE='fill-in-locally'
PROXMOX_VERIFY_TLS=true
PROXMOX_TIMEOUT=30
```

The confirmed MVP template is 136 (`snd-template-v2`).
The configuration is shared with the Deployer in `shared/config/proxmox.py` and
[docs/proxmox.md](../../docs/proxmox.md). There is no separate `PVE_*` configuration.
For a password, use `PROXMOX_AUTH_METHOD=password`, `PROXMOX_USERNAME` and
`PROXMOX_PASSWORD`. For private certificates, set `PROXMOX_CA_FILE`.
Token authentication sends `PVEAPIToken` and makes only the two GETs; a password
gets a ticket and uses `PVEAuthCookie`. No secret is returned.


TLS verification is on by default; use the infrastructure's CA when needed.
The realm must match the university account. The account needs permission to
read the node and the storage. `PROXMOX_STORAGE` is required. Do not share credentials or tickets, or turn on HTTP debug logs.

With the VPN on, run from the root:

```bash
python -m infrastructure.proxmox
```

This command reads `.env` with python-dotenv, without replacing exported variables,
and makes two real queries; in password mode it gets a ticket first. The Python service
does not read files implicitly: `configured_settings()` uses the environment.

```python
from infrastructure.proxmox.client import configured_settings
from infrastructure.proxmox import ProxmoxSettings, get_node_resources

# Inside an async function, with the variables already loaded by the application:
resources = await get_node_resources(configured_settings())
```

## How it works

1. Token: send `Authorization: PVEAPIToken=<token_name>=<token_value>`.
   Password: POST `/api2/json/access/ticket` and use `data.ticket` as `PVEAuthCookie`.
2. GET `/api2/json/nodes/{node}/status`.
3. GET `/api2/json/nodes/{node}/storage`, filtering by `PROXMOX_STORAGE`.

The POST is only for authentication; the infrastructure gets only GETs.
CSRFPreventionToken is not used, since there are no write operations. TFA
responses are not supported. Redirects are not followed. HTTP errors, timeouts, connection
errors or invalid responses raise ProxmoxError without credentials or the response body.

## Meaning of the data

- `cpu_logical_count`: logical processors (`cpuinfo.cpus`), not the number of
  physical cores or the vCPUs available to reserve.
- `cpu_usage_percent`: overall usage (`cpu` between 0 and 1 multiplied by 100).
- `memory_*_mib`: bytes divided by 1024² (MiB, not decimal MB).
- `memory_available_mib`: the available value the API reports. If missing, null;
  it is not made up from total-used. Free and available mean different things.
- `storage`: name, type, active/enabled/shared flags and total, used
  and available capacity in GiB (`total_gib`, `used_gib`, `available_gib`). GiB = bytes/1024³.
  This is the storage of the VM disks, not the node's root filesystem (`rootfs`).
  The space of a shared storage does not belong only to this node or to SND.
  An inactive storage may have null metrics; zero capacity is not made up.
- `uptime_seconds`: reported uptime, or null if missing.
- `observed_at`: UTC time of the observation. No online/offline state is made up:
  a connection error can be the VPN, permissions or the API being unavailable.

The two queries are sequential and are not an atomic snapshot.
`observed_at` is the end of the collection. If one query fails there is no partial
result: ProxmoxError is raised. A missing storage may mean lack of
visibility/permission and must not be read as zero space.

The observed available RAM does not subtract SND reservations and is no guarantee
for new deployments. That assessment belongs to the Resource Manager.

## Tests without infrastructure

```bash
python -m pytest tests/plugins/test_proxmox_plugin.py -q
```

They use httpx.MockTransport and fake credentials; they do not read .env or use the network.
