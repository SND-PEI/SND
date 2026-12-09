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
The iperf plugin is registered; ping metadata remains an error. Locally installed probes declare
`effect='active_probe', read_only=False` and require explicit application policy;
never label iperf as read-only to bypass the filter. Probe-specific duration,
rate, concurrency and process-cleanup controls belong to those implementations.

The Diagnosis agent/CLI still use the existing explicit tool list. Connecting
them to discovery is the planned plugin-integration branch, after iperf.
This registry can already be invoked directly as above with actual VMs, but the
automated tests use controlled transport and no live laboratory run is claimed.
No remediation, model invocation, authenticated API or new database writes are
introduced by registry discovery.


## Bounded iperf3 plugin

Keep iPerf3 in the MVP to measure communication under load in the virtualized
infrastructure. Radio is simulated: these are not physical mobile-network
measurements. Subscriber bitrate is not guaranteed throughput. There are no QoS
tests, performance thresholds, network-type profiles or remediation actions.

Enable `plugin_id=iperf`, `version=1.0.0` and `allow_active_probes=True`.
`iperf__run` requires `dnn`, `source_imsi`, `destination_imsi` for distinct UEs
in the same deployed DNN. The agent chooses each invocation independently:

| Argument | Meaning | Default |
| --- | --- | --- |
| `protocol` | `tcp` or `udp` | `tcp` |
| `duration` | Test duration, seconds | 3 |
| `bitrate` | Requested load in bps **per stream**, including TCP pacing | 1,000,000 |
| `streams` | Parallel streams within one test | 1 |
| `direction` | `forward`: source sends to destination; `reverse`: destination sends to source | `forward` |

Source is always the client and destination the temporary server; `-R` changes
traffic direction. Reports retain both identities, their discovered IPs, all
arguments, units and coverage. No host, port, namespace, SSH key or shell argument
is exposed. Schema validation and authorization happen before transport.

Operator budgets are loaded by the same stdlib module on worker and VM. Defaults
are 100,000,000 aggregate bps, 30 seconds, 4 streams and 375,000,000 requested
payload bytes per test. Validation uses `bitrate * streams` and
`bitrate * streams * duration / 8`; bitrate must be at least 1,000 bps.
These are infrastructure budgets, never criteria for good/bad performance.
Actual wire volume includes protocol overhead and pacing variation.

To override, provision an operator-owned `/etc/snd/iperf-limits.json` on worker
and VM (a worker may instead set `SND_IPERF_LIMITS` to its JSON path):

```json
{"max_aggregate_bitrate": 200000000, "max_duration": 60,
 "max_streams": 8, "max_bytes": 500000000}
```

Unknown keys, nonpositive/noninteger values and explicitly configured missing
files fail closed. Keep both configurations synchronized; the VM independently
rejects excess load even if the worker has a looser budget. Model arguments and
plugin metadata cannot raise these limits. Discovery describes current budgets.
A VM-wide nonblocking lock restricts concurrency to one test, including across
worker instances. The existing per-session 12-call budget bounds repeated load
(at most 12 times the per-test volume); a busy VM returns `unavailable`.

`install.yml` installs iperf3 in the UE template with automatic daemon setup
disabled. The check role only copies the checker and shared budget module; no
apt update/install occurs during deployment. Existing templates must be rebuilt
or replaced through the standard template preparation workflow (`install.yml`).
New deployments need a template containing iperf3 for this plugin to be available. An absent optional binary affects diagnosis,
not the ordinary deployment checks. The agent never installs packages.

The executor discovers real PDU namespaces/IPs, rejects missing/duplicate/out-of-
pool sessions, verifies iperf3 in both namespaces, chooses its port and confirms
socket ownership with `ss` before connecting. Processes inherit the VM lock.
For duration D: client watchdog D+10 seconds, wait D+12, server watchdog D+20,
remote command D+40 (TERM then KILL after 2 seconds), SSH D+50. Finally blocks
kill/reap owned groups on success, error or cancellation. A cancelled asyncio
worker thread can finish privately under these bounds; the registry session is
retired, and inherited locks/watchdogs protect against overlapping probes or
SSH loss. No killall, configuration change or repair is performed.

TCP reports sent/received bitrate (bps), retransmissions (count) when provided.
UDP reports sent/received bitrate, receiver jitter (ms), packets/lost packets
(count), loss (percent). Legacy receiver JSON also works in reverse mode. JSON
is capped at 16 KiB, and finite values, counters, units and loss consistency are
validated at execution and evidence boundaries.

| State | Meaning | Executed coverage |
| --- | --- | --- |
| `pass` | Completed test with valid metrics; **no performance certification** | 1/1 |
| `fail` | Recognized connection timeout/refusal/no-route/network-unreachable error while both PDU sessions remain unchanged and the owned listener is still running | 1/1 |
| `unavailable` | Missing prerequisites, absent/broken tool, unknown client error, invalid output, busy lock/port, watchdog timeout or interruption | 0/1 |

Failed/unavailable tests contain no invented zero measurements. Client exit code
alone never proves network failure. Normalized `fail` contributes unhealthy;
`unavailable` prevents a healthy claim when checks would otherwise pass.
`pass` only describes execution. A successful sample does not certify all peers.

The plugin collects evidence; the agent plans and interprets. The next integration
branch must connect discovery to the agent/CLI and supply the original prompt,
exact NetworkSpec, trusted deployment configuration/resources, earlier test
results and RAG knowledge. Select load/duration/streams/direction from that
context; repeat when evidence warrants it. Without explicit requirements or
references, present measurements and state that adequacy cannot be assessed.
No guaranteed speed may be inferred from subscribers or simulated radio.

Before merge, run real clone tests in **S2 and S3**: TCP/UDP, both directions,
multiple loads/durations/streams, communication failure with active sessions,
missing tool/session, timeout/cancellation, lock contention and process cleanup.
Record versions, arguments, metrics and before/after process/socket state.
Mocks and real local subprocess cleanup do not replace UE traffic acceptance.
Lab validation remains pending; the local inventory host was unreachable by SSH
and no Proxmox access was configured in this correction session.
