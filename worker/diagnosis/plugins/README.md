# Diagnosis plugin registry

This iteration provides discovery and execution for four installed plugins:

| Tool | Effect | Behaviour |
| --- | --- | --- |
| `checks__get_checks` | `active_probe` (`read_only=False`) | Refresh checks on owned deployment VMs, including existing Internet/gateway ICMP. |
| `logs__read_logs` | `observation` (`read_only=True`) | Read bounded current-run logs of known components in the deployment. |
| `ping__run` | `active_probe` (`read_only=False`) | Measure a same-DNN directed UE pair or bounded ring using live addresses. |
| `iperf__run` | `active_probe` (`read_only=False`) | Measure bounded TCP/UDP throughput and UDP jitter/loss for one same-DNN UE pair. |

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
budget, attribution, size limits and best-effort scrubbing. A three-VM check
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

The ping and iperf plugins are installed. Locally installed probes declare
`effect='active_probe', read_only=False` and require explicit application policy;
never label iperf as read-only to bypass the filter. Probe-specific duration,
rate, concurrency and process-cleanup controls belong to those implementations.

The Diagnosis agent/CLI now use this registry through a fresh DiagnosisSession.
The model sees only enabled tools permitted by application policy. The agent
requires explicit `allow_active_probes=True`; the trusted operator CLI authorizes
probes by default, with `--no-active-probes` to disable them. `--plugins` replaces
the local metadata catalog, and `--checks-only --tests` runs explicit measured
ping/iperf requests without the model. See [operator usage](../../../docs/diagnosis.md).
Automated tests control I/O; no live laboratory run is claimed.
No remediation, authenticated API or database writes are introduced.


## Measured ping plugin

Enable metadata `plugin_id=ping`, `version=1.0.0` and construct the registry with
`allow_active_probes=True`. Discovery does not generate traffic. The model-facing
query accepts only optional `dnn`, paired `source_imsi`/`destination_imsi`,
`packets` (1–5, default 3) and `max_pairs` (1–16, default 16). The collector
validates the DNN/UE identities against the exact deployed spec using the same
IMSI derivation as the configuration generator before consuming a remote attempt.
There is no host, destination-IP, namespace or shell-command argument.

```python
# repository also contains enabled ping metadata, version 1.0.0
await registry.execute('ping__run', {})  # directed ring within each configured DNN
await registry.execute('ping__run', {
    'dnn': dnn_name, 'source_imsi': source_ue_imsi,
    'destination_imsi': destination_ue_imsi, 'packets': 3,
})  # one direction; reverse it explicitly for the reverse test
```

The fixed remote command `snd-check --ping-json` discovers actual namespaces and
TUN IPv4 addresses. It uses expected identities to choose pairs, so a missing UE
is not silently replaced by another neighbour. Duplicate or out-of-pool live
addresses prevent affected probes. A single UE is not applicable for peer
traffic. Cross-DNN/slice and external destinations are not exposed by this tool;
the legacy Internet/gateway baseline checks remain unchanged.

Each probe records source/destination IMSIs and observed IPs, status and typed
measurements: transmitted/received counts, packet loss percent and RTT min/avg/max
in milliseconds when reported. Metrics remain per-pair in `evidence.output.probes`,
not an ambiguous aggregate. The aggregate `result` lists targets and coverage.
The host validates wire version, exact DNN/pair scope, distinct in-pool addresses,
packet counts, units, loss arithmetic and measured coverage. Invalid/oversized
reports are unavailable, never successful observations.

Reachability passes if at least one echo reply arrived. Partial loss remains a
measurement, not an invented quality threshold. Zero replies with a valid summary
is a measured failure; missing binary/privilege/session, invalid summary and
transport timeout are unavailable, without fabricated 100% loss or RTT. Bounded
samples with some but not all expected pairs measured are partial. A known failed
probe retains fail status even when other pairs are unmeasured; coverage is still
reported. Coverage counts valid measured pairs, not selected pairs or launches.

Each call consumes one of the shared 12 remote attempts and limits traffic to
16 concurrent pairs, at most five packets each, a 10-second discovery window
and a 22-second overall discovery/probe budget; discovery checks its window between
commands, each of which retains its existing five-second timeout. Ping has its
own eight-second deadline; owned processes are drained/killed in finally. Quiet
numeric output under LC_ALL=C keeps per-process summaries small. No killall,
route change, firewall edit, service restart or remedial action is used.

Existing VMs require the updated checker installed by the Ansible check role.
The new flag returns a versioned report; unsupported versions/flags fail as
unavailable. The old `--ue-peers-only` and baseline check behaviours are preserved.
SSH capture still buffers before the 16 KiB evidence cap. The agent/CLI now
use the measured ping plugin through the registry; `--ue-peers` selects its initial ring.


## Bounded iperf3 plugin

Enable `plugin_id=iperf`, `version=1.0.0` and `allow_active_probes=True`.
`iperf__run` requires `dnn`, `source_imsi`, `destination_imsi` for distinct UEs
in the same deployed DNN. Optional `protocol` is tcp (default) or udp;
`duration` is 1–5 seconds (default 3); `bitrate` is a target rate of
1,000–10,000,000 bps (default 1,000,000), including TCP pacing. One stream,
one direction, one pair per call; no reverse, unlimited-rate, host, port,
namespace, shell, or repair arguments. The shared 12-call collector budget applies.

The check role provisions iperf3 on UE hosts with automatic daemon setup disabled.
Existing VMs require an operator deployment update; the agent never installs it.
The executor discovers live PDU addresses, rejects missing/duplicate/out-of-pool
sessions, and serializes iperf sessions with a VM-wide nonblocking file lock.
It chooses a high port and confirms the listening process belongs to its own
server process group before connecting; collisions return unavailable. A one-off
server and client have independent watchdogs and inherit the lock descriptor,
so a surviving probe keeps the lock if its Python parent exits. Finally blocks kill/reap only owned
groups. The entire remote command also has a 24-second watchdog below SSH's
30-second timeout. Cancellation of a worker thread may finish privately under
these bounds; process cleanup on a real VM remains part of lab acceptance.

TCP reports sent/received bitrate and retransmissions when provided. UDP reports
sent/received bitrate, receiver jitter, packets/loss; older iperf3 uses server JSON
for receiver statistics. JSON is capped at 16 KiB before parsing. A completed
measurement is `pass` for execution, not a performance certification. No throughput
threshold is assumed. Tool errors, absent sessions/binary, busy ports/locks,
timeouts and invalid reports are `unavailable`, with no invented zero metrics.
See [upstream options](https://software.es.net/iperf/invoking.html) and
[iperf3 3.9 JSON implementation](https://github.com/esnet/iperf/blob/3.9/src/iperf_api.c).

The Diagnosis agent/CLI discover this plugin when enabled and probes are authorized.
No live iperf/Skynet acceptance is claimed here.
