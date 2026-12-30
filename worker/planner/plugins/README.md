# Planner Plugin Registry

The Registry loads the enabled plugins using the shared contract
`shared.interfaces.plugin_repository.PluginRepository` and the model
`shared.models.plugin.PluginMetadata`. It creates no tables and does not duplicate the DB models.

## Connecting to the database

The application provides a SQLAlchemy session and the allowed local implementations:

```python
from app.repositories.plugin_repository import SQLAlchemyPluginRepository
from worker.planner.plugins import create_registry

# session: AsyncSession provided by the application.
registry = create_registry(SQLAlchemyPluginRepository(session))
await registry.load()
tools = registry.list_tools()
result = await registry.execute("proxmox__get_resources", {})
```

Run with the root and `backend/` in PYTHONPATH. The factories receive a
`PluginMetadata`, including `config`, and return an object with `plugin_id`,
`version` and `get_tools()`. The ID and the version must match the record.
The factory must validate the plugin's own configuration. Credentials stay
in environment variables/protected configuration, not in the Planner's descriptors.

The DB stores metadata and configuration; the Python code and the tool definitions
stay in the project. A record does not install code. Only the factories
explicitly provided can be used; the DB cannot name imports.

## Execution

- `await load()` reads `list_enabled()` without writing to the DB.
- `list_tools()` returns name, description, input JSON Schema and `read_only`.
- `await execute(name, arguments)` validates arguments and runs the tool.
- `async def` handlers are awaited. Synchronous handlers run in a thread;
  they must not share an AsyncSession or other objects tied to an event loop.
- Results must be JSON compatible. For Pydantic models, the handler
  must return `model_dump(mode="json")`.
- Only tools with `read_only=True` are exposed. This declaration is not a sandbox:
  the handlers must be reviewed and use credentials with read permissions.
- Load failures invalidate the previous catalog; execution and
  persistence failures do not expose the providers' internal messages.

The catalog is a snapshot of the last load. After enabling/disabling a
plugin in the administration, call `await load()` before starting a new Planner
cycle. There is no automatic update or revocation of calls already running.
Load it outside concurrent tool execution; the session belongs to the application.

`InMemoryPluginRepository` implements the same async contract for tests,
including `get_plugin`, `list_enabled` and `set_enabled`. The Registry only reads.

## Tests

```bash
python -m pytest tests/plugins -q
```

The tests use in-memory metadata and simulated services, without a real Proxmox
or PostgreSQL.


## Proxmox plugin

`create_registry(repository)` explicitly maps `proxmox` to `ProxmoxPlugin`.
The plugin only offers `proxmox__get_resources`, with arguments `{}`.
The Planner cannot choose another server, node, storage or credentials.
Loading validates the configuration but does not contact Proxmox; each execution
authenticates and makes the two read queries of the existing client.

Metadata expected in the `plugins` table (not inserted automatically):

```json
{
  "plugin_id": "proxmox",
  "name": "Proxmox Resource Manager",
  "description": "Observed node and VM storage resources",
  "version": "1.0.0",
  "enabled": true,
  "config": {"node": "flux-node5", "storage": "performance"}
}
```

An administrator or a controlled seed must create this record using the existing
ORM model. The Registry does not write to the DB or enable plugins on its own.

The configuration accepts only `node` and `storage`, both optional; when present,
they replace the environment values. The other options come from `shared/config/proxmox.py`, with `PROXMOX_*`,
the same configuration as the Deployer. It supports token and password, a private CA and a timeout.
See [Proxmox configuration](../../../docs/proxmox.md).
The process must receive these variables; the plugin does not load `.env` automatically.

To test the Registry → plugin → HTTP client path without real access:

```bash
python -m pytest tests/plugins/test_proxmox_plugin.py -q
```


## RAG plugin

`create_registry` also allows `rag` → `RagPlugin`, version `1.0.0`.
The tool `rag__search(query, top_k=6)` searches an index already prepared, without writing.
The factory receives an empty config; the model, endpoint and index path come from the environment.
See the [RAG README](../../rag/README.md). Do not enable it in the DB before preparing the index.
