# Diagnosis

Diagnosis observes a deployed SND network and explains its current state. It is
strictly informative: it does not propose repairs, generate replacement plans,
execute arbitrary commands or change network configuration. The agent responds
in English and supports its explanation with collected evidence.

## Request and result

`DiagnosisRequest` binds a validated NetworkSpec v3 and its exact revision to
`deployment_id`, `job_id` and `spec_id`. The trusted caller supplies the deployment's
VM inventory: one `all` VM or separate `core`, `gnb` and `ue` VMs. Partial deployment
failures and missing VM addresses can be represented. The caller must authorize
the request and its targets before invoking Diagnosis; the operator CLI trusts
its input file and does not perform backend ownership checks.

Use `purpose="health_check"` to inspect a previously successful deployment. The
request's `failure` field contains the previous deployment observation, not proof
of present health. Diagnosis refreshes checks before interpreting the network.

`DiagnosisResult` contains:

| Field | Meaning |
| --- | --- |
| `health` | `healthy`, `unhealthy` or `unknown`, computed from fresh observations. |
| `outcome` | `healthy`, `diagnosed` or `inconclusive`. |
| `summary` | An explanation of the observations and their limits. |
| `cause` | An optional probable cause, supported by evidence. |
| `cause_evidence_ids` | Unique references to evidence attached by the application. |
| `evidence` | Attributed, scrubbed observations collected for this request. |

Healthy and inconclusive results cannot claim a cause. Unknown fields, including
repair proposals and commands, are rejected. Python attaches deployment identity
and actual evidence; the model cannot replace them. An observed SSH/VM availability
failure can support an availability explanation, but it does not establish an
underlying cause. Invalid arguments, malformed tool output and exhausted budgets
are not evidence of network faults.

## Evidence collection

`EvidenceCollector` copies the trusted request and uses fixed commands over SSH.
The model can select a supported query, but cannot supply a host, credential or
shell command. `get_checks` runs `snd-check` separately on each VM so a connection
failure does not hide observations from other VMs. Checks cover services,
subscribers, registration, PDU sessions, slices, forwarding/NAT and connectivity.
An earlier successful deployment does not substitute for these fresh checks.

`read_logs` accepts these validated arguments:

| Argument | Behaviour |
| --- | --- |
| `source` | A supported core NF, `gnb`, or `ue:<group>` for a group in the request's spec. The agent receives the valid source names. |
| `since` | `"deploy"` by default, or a string containing a number of minutes, such as `"30"`. Minute queries can include earlier service invocations and crashes before a restart. |
| `contains` | Optional case-insensitive text filter, at most 200 characters. |
| `limit` | At most 100 lines; default 50. |

Core sources come from the existing snd-logs NF definitions; VM selection reuses
the deployment tool's routing. A successful log read is an observation with
`result.status="not_run"`, not a passed network health test. An empty log does
not prove that a service is healthy. Unavailable observations and measured failed
checks remain distinct. Result states also include `partial` and `not_applicable`
when their coverage requires them; no measurements are invented from exit codes.

Each tool output is bounded to 16,384 serialized UTF-8 bytes. Large log responses
retain whole scrubbed entries with explicit truncation and omission counts.
Credential scrubbing is best-effort: SSH and journal output are buffered before
the context cap, so the cap is not a transport-memory limit. Returned evidence
is copied so callers cannot mutate the collector's stored observations.

## Agent execution

`DiagnosisAgent` uses the existing asynchronous Skynet client. Complete healthy
initial checks return their evidence immediately without invoking the model.
Missing, failed or incomplete observations do not use that shortcut. Health
covers only the observations performed: it does not certify unmeasured
performance, all-pairs connectivity or an unobserved root cause.

Otherwise, the model can request the available tools and produce a final answer.
Logs, tool output and other supplied text are untrusted data. The agent validates
schema fields and evidence references locally, scrubs generated text, and returns
the concrete validation error to the model for bounded correction attempts.

Tool calls above the allowed budget are refused without discarding existing
evidence. Budget feedback lets the model finish with the information already
collected. Further tool execution is stopped near the overall deadline to leave
time for the final answer. Cancellation and unexpected internal errors are not
classified as evidence-budget exhaustion.

## Operator CLI

Prepare an operator-owned request JSON from the actual deployment's NetworkSpec,
revision, IDs, VM inventory and saved deployment result. Do not use fixture IPs
or another deployment's targets.

```bash
python -m worker.diagnosis --request /private/request.json --checks-only
python -m worker.diagnosis --request /private/request.json
```

The first command performs real SSH collection without contacting the model.
The second uses Skynet when the initial observations need interpretation.
Configure `SND_SSH_KEY` and the existing `SKYNET_*` settings;
`DIAGNOSIS_MODEL` optionally overrides `PLANNER_MODEL`. The CLI loads the root
`.env` without overriding exported variables. Importing the module or requesting
`--help` does not contact the network.

## Connectivity

Baseline checks include Internet/gateway ICMP. The UE peer checker uses
dynamically discovered namespaces and current TUN IPs to probe a directed ring
within each DNN. Two UEs are checked both ways; a single UE is not a successful
peer-traffic test. Missing sessions, out-of-pool/duplicate addresses and incomplete
coverage are explicit. A selected probe that is unavailable or partial cannot
establish healthy coverage.

Interpret the checker report's actual sample, targets and directions; a ring is
not an all-pairs or cross-DNN policy test. Packet loss and RTT, when reported,
are observations rather than universal performance verdicts. UERANSIM RTT depends
on topology and VM load and does not establish mobile radio latency or QoS.
Available CLI options can be inspected with `python -m worker.diagnosis --help`.

## Plugin registry

`worker.diagnosis.plugins.create_registry` exposes the deployment-bound adapters
of the existing collectors. The agent and CLI use their explicit tool list;
registry execution is also available directly as a library.

| Tool | Effect | Behaviour |
| --- | --- | --- |
| `checks__get_checks` | `observation`, `read_only=True` | Refresh checks on the request's VMs. |
| `logs__read_logs` | `observation`, `read_only=True` | Read bounded logs using the validated log query. |

Both built-ins are available with the default policy when enabled in metadata.
`allow_active_probes=False` does not hide normal checks. Other tools classified
as active probes require explicit application authorization and enabled metadata;
mutation tools cannot be enabled. Plugin classifications come from installed
local code, not model input or database configuration.

The shared implementation lives in `worker/plugins/`. Compatibility exports in
`worker/planner/plugins/` preserve the Planner's observation-only interface.
Plugin metadata uses the existing `plugins` table with an `agent` owner. Repository
queries and registry loading filter records by owner, so another agent's enabled
plugins do not break discovery. An unknown enabled plugin still fails within its
owner's scope. Migration `f719c6a08321` preserves existing records, assigning
`checks`/`logs` to Diagnosis and other legacy records to Planner. Apply the migration
before using the SQL-backed repository; new metadata should declare its owner.

```python
from shared.models.plugin import PluginMetadata
from worker.diagnosis.plugins import create_registry, InMemoryPluginRepository

async def collect(request):
    repository = InMemoryPluginRepository([
        PluginMetadata(plugin_id=name, agent="diagnosis", name=name,
                       description="Deployment observations", version="1.0.0",
                       enabled=True)
        for name in ("checks", "logs")
    ])
    registry = create_registry(repository, request)
    await registry.load()
    checks = await registry.execute("checks__get_checks", {})
    logs = await registry.execute("logs__read_logs", {
        "source": "amf", "since": "30", "limit": 20,
    })
    return checks, logs, registry.evidence
```

Loading validates IDs, versions, configuration and schemas without executing
SSH or model calls. Metadata selects installed factories; it cannot provide code,
hosts, credentials or commands. The built-ins require empty plugin configuration.
Enable/disable changes take effect on reload; a failed reload makes the registry
unavailable rather than retaining stale tools.

Create one registry per authorized diagnosis attempt. Execution and reload are
serialized, and both adapters share the collector's evidence and remote-call
budget. Results contain `evidence` and `remaining_calls`. Cancellation retires
the session because an in-flight SSH thread may still finish; create a new
registry instead of reusing it. The caller owns authorization and the overall
deadline. Invalid arguments raise Pydantic `ValidationError`; discovery and
handler failures are exposed as sanitized `RegistryError` messages.

## Limits and failure handling

Defaults are eight model rounds, twelve model tool calls, twelve remote
collection attempts, two invalid-answer corrections, 64 KiB per model message,
256 KiB serialized context and 300 seconds overall. The agent's timeout can be
configured up to 600 seconds. A three-VM check consumes three remote attempts.
Existing SSH limits bound individual remote calls. Cancelling an asyncio task
cannot terminate an already running SSH worker thread; that operation may finish
under its existing transport timeout.

The optional iperf plugin is callable through the registry; the model/CLI
discovery integration belongs to the next PR. No performance acceptance
threshold is configured. Diagnosis does not expose authenticated API execution or
persist diagnosis results here; existing placeholder diagnosis routes return
501. These limits must not be interpreted as implemented measurements or services.

Automated tests use controlled transports. Before merge, live model acceptance
must cover a healthy and a failing deployment, valid log-source selection,
evidence references, validation feedback, budget exhaustion and execution within
the overall deadline. Automated results do not establish live network access or
model causal accuracy.

### iperf3 plugin

The MVP includes `iperf__run` for real TCP/UDP measurements between authorized
same-DNN UEs. The caller selects bitrate per stream, duration, parallel streams,
UE pair and forward/reverse direction. Operator configuration bounds aggregate
bitrate, duration, streams and requested traffic volume; the VM lock permits one
test at a time. Enable Diagnosis-owned metadata for `plugin_id=iperf`, version
`1.0.0`, and construct the registry with `allow_active_probes=True`. Arguments
are `dnn`, `source_imsi`, `destination_imsi`, `protocol` (tcp/udp), `duration`
(default 3 seconds), `bitrate` (default 1,000,000 bps per stream), `streams`
(default 1) and `direction` (forward/reverse, default forward). There is no
model-supplied host, namespace, port or command.

Operator defaults in `shared/iperf_limits.py` are 100,000,000 aggregate bps,
30 seconds, four streams and 375,000,000 requested payload bytes. Provision
`/etc/snd/iperf-limits.json` on worker/VM, or set `SND_IPERF_LIMITS`, to override
`max_aggregate_bitrate`, `max_duration`, `max_streams` and `max_bytes`.
Unknown keys, nonpositive/noninteger values and explicitly missing configuration
fail closed. These are resource budgets, never performance criteria. The shared
12-call budget and one-test-per-VM lock bound repeated/concurrent load.

Source is the client and destination the owned temporary server; reverse mode
changes the sender. The executor discovers live PDU namespaces/IPs, validates
same-DNN membership, checks listener process-group ownership and kills/reaps only
owned groups. For duration D, client/server watchdogs are D+10/D+20 seconds,
the remote command timeout is D+40 and SSH timeout D+50. Missing tools, unsafe
configuration, changed sessions, unknown errors and interruption are unavailable.
Recognized connection errors require unchanged live sessions and a still-owned
operational listener to establish failure. Failed/unavailable tests invent no
zero-valued metrics.

The template preparation playbook installs iperf3. Deployments do not install
this optional tool or contact Ubuntu mirrors for it. Metrics include sent and
received bitrate, TCP retransmissions, and UDP receiver jitter/loss. A completed
valid test is `pass`, observed communication failure with operational tools and
active sessions is `fail`, and missing prerequisites/execution errors are
`unavailable`. Only pass has measurements; pass/fail count as executed coverage.
The normalized evidence carries these states to the diagnostic report/health.

Radio is simulated and subscriber bitrate is not guaranteed performance. These
measurements describe the virtualized environment; no QoS tests or acceptance
thresholds exist. The plugin collects; the agent interprets using explicit user
requirements and deployment/knowledge context, acknowledging missing references.
Agent registry discovery, original-prompt handoff and RAG belong to subsequent
integration branches. The plugin is callable directly through the registry now.
Real clone acceptance in S2 and S3 is required before merge and remains pending.
