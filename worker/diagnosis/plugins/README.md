# Diagnosis plugin registry

This iteration provides discovery and execution for two installed plugins:

| Tool | Effect | Behaviour |
| --- | --- | --- |
| `checks__get_checks` | `active_probe` (`read_only=False`) | Refresh checks on owned deployment VMs, including Internet/gateway ICMP and the same-DNN UE ring, with loss/average RTT in detail when available. |
| `logs__read_logs` | `observation` (`read_only=True`) | Read bounded current-run logs of known components in the deployment. |

It reuses the provider-independent registry in `worker/plugins`. Existing
Planner imports remain compatible through its observation-only facade. The
Planner never gains active probes through this change. Mutation tools are not
an allowed registry policy, even if a metadata record enables their plugin.
Local code/factories define handlers and classifications; this is not a sandbox
for executing untrusted plugin code or a way to load Python from the database.

## Real usage

Construct a separate session for each authorized deployment/diagnosis attempt.
The backend/operator must authorize the request first. Its copied VM/spec
snapshot is internal; model arguments cannot supply a host, credential or SSH
command. Current plugin config is empty and rejects target overrides.

```python
import json
from pathlib import Path
from shared.models.diagnosis import DiagnosisRequest
from shared.models.plugin import PluginMetadata
from worker.diagnosis.plugins import create_registry, InMemoryPluginRepository

request = DiagnosisRequest.model_validate_json(Path('/private/request.json').read_text())
repository = InMemoryPluginRepository([
    PluginMetadata(plugin_id=name, name=name, description='Deployment diagnostics',
                   version='1.0.0', enabled=True)
    for name in ('checks', 'logs')
])
registry = create_registry(repository, request, allow_active_probes=True)
await registry.load()
print(registry.list_tools())
checks = await registry.execute('checks__get_checks', {})  # real SSH + snd-check
logs = await registry.execute('logs__read_logs', {'source': 'amf', 'limit': 20})
evidence = registry.evidence
```

The in-memory repository stores metadata, not fake tool replies. Another
implementation of the shared `PluginRepository` protocol may supply metadata
from persistence. Supply metadata for this agent's installed plugins; an enabled
unknown plugin fails discovery instead of silently executing a different agent's
tool. This branch does not add database agent scoping or API orchestration.

`allow_active_probes` defaults to false and accepts only a boolean. With default
policy only logs are exposed. A plugin must also be enabled in metadata: policy
alone cannot enable it. Loading validates the installed plugin ID/version and
schemas but runs no SSH/model call. Disabled records are not initialized.
Enable/disable changes take effect on reload. A failed reload invalidates the
registry. Plugin IDs/versions/configs are not supplied by the LLM.

## Session semantics

Tool arguments use strict Pydantic validation and reject unknown fields.
The real evidence collector enforces permitted log sources, shared 12-attempt
budget, attribution, size limits and best-effort scrubbing. Large check reports
retain prioritized details with exact aggregate counts and explicit omissions;
the 16 KiB/100-item bounds are unchanged. Sample coverage concerns the selected
UEs, not the whole network. get_checks is the only source of ping observations. A three-VM check
consumes three attempts. Read failures remain unavailable/failed evidence,
not invented healthy results. Results contain JSON `evidence` and
`remaining_calls`; snapshots cannot mutate stored evidence.

Execution and reload are serialized per session. A cancelled active call retires
the session, because cancelling asyncio cannot stop an already running SSH
thread. Further execution/discovery/reload is rejected; create a new session.
The old read-only/probe operation may finish under existing SSH timeouts, but
cannot race with another call on that collector. Different sessions share no
targets, evidence or budget. The caller still owns overall job deadlines and
must avoid overlapping expensive probes on the same deployment.

`RegistryError` reports unavailable tools, discovery errors and sanitized handler
failures. Invalid arguments raise Pydantic `ValidationError`; external callers
must format safe feedback without logging raw secret input. Cancellation
propagates. The generic registry validates JSON results; this branch's built-ins
also retain the existing bounded collector behaviour. Existing stdout/journal
buffering limits remain unchanged.

## Remaining steps

The dedicated ping plugin is deferred for the MVP (PR #94 review). Existing
checks carry packet counts, loss and RTT without universal quality thresholds.
No ping/iperf plugin is registered here. Their enabled metadata is an error until
an implementation is installed. Future locally installed probes declare
`effect='active_probe', read_only=False` and require explicit application policy;
never label iperf as read-only to bypass the filter. Probe-specific duration,
rate, concurrency and process-cleanup controls belong to those implementations.

The Diagnosis agent/CLI still use the existing explicit tool list. Connecting
them to discovery is the planned plugin-integration branch, after ping/iperf.
This registry can already be invoked directly as above with actual VMs, but the
automated tests use controlled transport and no live laboratory run is claimed.
No remediation, model invocation, authenticated API or new database writes are
introduced by registry discovery.
