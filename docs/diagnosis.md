# Diagnosis contracts — informative assessment

This iteration defines the shared handoff for a Diagnosis agent that explains
observations and problems. Diagnosis does not propose replacement plans,
commands or repairs. Plugin implementations and agent integration follow in
separate branches.

`DiagnosisRequest` binds a validated NetworkSpec v3 and exact revision to
backend deployment/job/spec IDs. The trusted caller supplies the deployment's
VM list, supporting one `all` VM or split `core`, `gnb`, `ue` roles, including
partial failures and null addresses. Duplicate roles/VM IDs are rejected.
`purpose=health_check` accepts a previously successful deployment; the legacy
`failure` field holds the previous observation, not proof of present health.

`DiagnosisResult` contains health (`healthy`, `unhealthy`, `unknown`), outcome
(`healthy`, `diagnosed`, `inconclusive`), summary, optional probable cause and
actual evidence. Diagnosed causes need unique valid evidence references.
Healthy/inconclusive results cannot claim a cause. Unknown extra fields,
including correction proposals and commands, are rejected. Identity and evidence
must be attached by code, not accepted from model assertions. Traceability alone
does not prove that a causal explanation is correct.

`DiagnosticTestResult` prepares a common result format for existing tools and
generic measurement plugins: pass, fail, unavailable, not_applicable, not_run or
partial; targets; detail; optional coverage and measurements with explicit
units. Incomplete/empty coverage cannot pass. Unexecuted tests cannot claim
measurements. Non-finite/negative values and invalid percentages are rejected.
This schema does not implement iperf or judge unconfigured throughput thresholds.
`DiagnosisEvidence.result` may hold this normalized result alongside bounded
raw output. Generic measurement contracts and the reserved iperf evidence identity remain available.

Legacy fix-proposal database models/API stubs predate Diagnosis and remain
outside this flow. Their placeholder schemas are not connected to the agent;
no unrelated history or table is deleted here. Existing diagnosis routes still
return 501. No ownership enforcement, persistence, network calls, approval or
repair execution is introduced by this contract branch.

Runtime integration must distinguish unavailable observations from network
failures and report actual coverage. A healthy claim requires the expected
fresh checks to pass, not an earlier deployment's success or absent evidence.
The next branches retain real SSH probes and make the agent strictly informative;
then add a shared plugin registry, contextual measurement tools, agent integration,
live acceptance, persistence, jobs/API and UI. Correction review/execution is
outside the current plan. Real laboratory acceptance remains mandatory; schema
unit tests do not establish live network/model accuracy.

## Evidence implementation

`EvidenceCollector` copies the trusted request, calls existing tools over real
SSH, attributes records to VM roles and returns defensive copies. Checks query
each VM separately; logs are restricted to known core functions, gNB and UE
groups in the spec. Missing targets, timeouts and malformed JSON become explicit errors. Large
check reports retain bounded details plus exact counts and explicit omissions. Twelve attempts and 16 KiB per output bound a
session; logs accept at most 100 lines and a 200-character filter. Credential
scrubbing is best-effort; raw SSH/journal capture still buffers before this cap.

The normal `snd-check`, installed by the existing Ansible check role, discovers
UE namespaces/current TUN IPs and probes a directed ring in each DNN. It selects
up to 64 UEs per DNN before discovery. Coverage reports total UEs, selected UEs,
discovered sample sessions, expected probes, started probes and measured probes.
Successful sampling of 64 out of 100 UEs passes sample coverage; the remaining
36 UEs are explicitly outside this sample, not missing sessions. Missing sampled
sessions and expired discovery/start windows prevent complete sample coverage.
Discovery alternates between DNNs, with a fair share of the discovery time
budget per DNN and bounded command timeouts; probe starts also alternate.
With two UEs it tests both directions; with one, peer traffic is not applicable.
It uses live PDU addresses, never changes routes/firewalls, and does not claim
all-pairs coverage. Existing VMs need the updated script. The same normal report
also tests services, subscribers, gNB/UE registration, PDU sessions, slices,
NAT/forwarding and Internet/gateway ICMP. `get_checks` is the only connectivity
evidence source; there is no separate peer command, tool or request flag.

Each record additionally exposes a normalized `DiagnosticTestResult`. Absent
or invalid reports are unavailable; actual failed checks fail; limited coverage
is partial; single-UE ring coverage explicitly states that traffic is not applicable. Scrubbed
output is retained within the bounds described below. Measurements are not invented from exit codes.
This collector is the executor boundary for later registry adapters, not the
plugin registry itself. Live acceptance, plugin integration, persistence and
API execution remain separate work; no correction operations are introduced.

## Informational agent and operator CLI

`DiagnosisAgent` uses the existing async Skynet client and a bounded tool loop.
Its output schema exposes only outcome, summary, optional cause and supporting
evidence references. There is no proposal/repair field or correction generator.
The prompt explicitly excludes repair suggestions and instructions; unexpected
fields such as proposal/remediation/commands are rejected. Cause references and
identity are checked locally against the collector's actual records. Model text
is not proof of causal correctness; live model acceptance remains necessary.

Fresh baseline checks run once at the start, including the same-DNN ring through
normal snd-check on the UE VM. The model may refresh them with get_checks and
read logs. There is no separate tool or automatic second call for UE traffic.
Health describes the executed checks/sample, not acceptable loss/RTT, iperf or
all-pairs coverage. A failed/incomplete selected sample cannot establish healthy
coverage. The agent tool list is still explicit; the shared plugin registry
exists for checks/logs. Iperf, agent registry integration and Diagnosis RAG
retrieval belong to later branches. Existing RAG and generic plugin support are
preserved; this correction adds no QoS or universal performance baseline.

The CLI uses actual SSH and, by default, actual Skynet, loading the root `.env`
like Planner without overriding exported variables:

```bash
python -m worker.diagnosis --request /private/request.json --checks-only
python -m worker.diagnosis --request /private/request.json --checks-only
python -m worker.diagnosis --request /private/request.json
```

Prepare the trusted operator-owned request from the exact deployed NetworkSpec,
its IDs/revision and saved run_deployment result, never fixture IPs. Configure
SND_SSH_KEY and the existing SKYNET_* variables; DIAGNOSIS_MODEL optionally
overrides PLANNER_MODEL. Checks-only needs no model credentials. Help/import do
not contact the network. The CLI trusts the request file; authenticated backend
ownership checks will be implemented in the dedicated integration branch.

Limits remain 8 model rounds, 12 model tool invocations and 12 remote attempts,
2 invalid-answer correction attempts, 64 KiB per model message, 256 KiB serialized
context and 300 seconds overall (configurable to 600). Known model failures and
budget/time limits preserve evidence with safe explanations. Caller cancellation
propagates; an in-flight read-only SSH thread may finish under the per-VM SSH
timeout. It cannot change a returned snapshot. No automatic repair runs.

The [current plan](diagnosis-plan.md) adds registry, ping/iperf plugins and agent
integration before real one/three-VM acceptance, persistence, jobs/API and UI.
Automated mocks are confined to tests; they validate code paths but do not
replace live acceptance. Diagnosis API endpoints remain 501. No database or
approval workflow is activated here.


## Shared registry (iteration 4)

`worker.diagnosis.plugins.create_registry` now discovers `checks__get_checks`
and `logs__read_logs` and executes the real evidence collector, sharing its
session budget. The common registry lives in `worker/plugins`; existing Planner
imports retain an observation-only facade. Checks include ICMP and are explicitly
active probes, disabled unless the application passes `allow_active_probes=True`.
Mutation tools cannot be enabled through that policy. Calls/reloads are serialized
per deployment session; cancellation retires the session rather than reusing a
collector while an old SSH thread might still finish.

See [the plugin usage and policies](../worker/diagnosis/plugins/README.md).
Discovery performs no network calls, metadata selects only installed local
handlers, and strict schemas exclude caller-selected hosts/commands. Ping/iperf
plugins and agent/CLI discovery integration remain later steps. Earlier references
to the registry as future work describe the agent connection, not this new library.

## PR #94 review: bounded connectivity evidence

The normal checker runs `ping -n -q -c 3 -W 2`, with a separate
`communicate` timeout and owned-process cleanup. It does not use a ping deadline
that could increase transmitted packets beyond the requested count. Captured
real iputils 20240117 success and total-loss outputs are regression fixtures. Additional
cases cover partial loss, one/two transmitted packets and execution errors.
A valid zero-reply summary is measured 100% loss without a fabricated zero RTT.
Execution failures/timeouts/invalid output remain unavailable observations.

Checks contain loss (%) and available average RTT (ms) in `detail`, without
redundant measurement lists. Isolation details distinguish the gateway address
and external 8.8.8.8 destination. A reachable gateway and measured total external
loss satisfy isolation; an unavailable external probe never proves isolation.
A reply establishes reachability, not acceptable network performance.

The 16,384-byte and 100-item context limits remain unchanged. Reports that fit
are preserved. Larger reports contain up to 100 check details, prioritizing
failures and sample coverage, plus `report_summary`: total/pass/fail counts,
counts by check name, original error-line count, and exact counts of omitted
passed/failed details and error lines. `details_complete=false` explicitly
identifies detail aggregation. Oversized individual entries are omitted whole,
not silently cut. If grouped names themselves exceed the budget, group detail
omission is explicit while overall failure counts remain. Redaction precedes
size selection. Normalization/observed health use full-report counts, so an
omitted failure/error cannot become a successful observation. Generic Diagnosis
measurement contracts are retained for other plugins.

Controlled-runtime size measurements (JSON UTF-8 bytes, not VM observations):

| Scenario | Checks | Before (663224f) | Checker now | Agent output | Omitted check details |
| --- | ---: | ---: | ---: | ---: | ---: |
| S1, 1 UE | 21 | 2,226 | 2,099 | 2,099 | 0 |
| S2, 10 UEs | 67 | 14,069 | 7,275 | 7,275 | 0 |
| S3, 1 UE / 2 DNNs | 24 | 3,180 | 2,742 | 2,742 | 0 |
| S3, 2 UEs / 2 DNNs | 34 | 6,763 | 3,987 | 3,987 | 0 |
| 64 UEs | 337 | 82,163 | 37,569 | 14,253 | 237 |
| 65 UEs | 341 | 82,917 | 37,965 | 14,206 | 241 |
| 100 UEs | 481 | 109,243 | 52,041 | 12,825 | 381 |

These measurements run actual checker code with controlled services/sessions and
iputils summaries using generated scenario expectations. They do not measure
live get_checks on a clone. Before the sample fix, the healthy 65/100-UE cases
failed coverage; the revised checker passes these selected samples explicitly.

No universal loss/RTT thresholds or numeric RAG baselines are introduced.
UERANSIM measurements depend on topology, VM load and where traffic crosses
VMs, and cannot establish mobile radio latency or QoS. The agent interprets the
observations and deployment context, with applicable Knowledge Base documents
when supplied by the subsequent RAG integration. Without contextual expectations
it reports measurements without asserting good/bad performance.

Automated validation: the full suite passed with 853 tests and 18 skipped
(database integration without a configured disposable database). Regression
coverage includes loss/errors, 1/2/64/65/100 UEs, multi-DNN fairness, missing
sampled sessions, deadlines, redaction-aware evidence limits, omitted failures
and actual delivery of aggregated observations to the model loop.

### Live acceptance — blocking before merge

Actual S2/S3 clones and a deployment with more than 64 UEs have not been tested.
The inspected workspace has no root .env, exported SSH/Proxmox credentials or
identified disposable deployment request. Host ping execution is not clone
acceptance. Do not merge until the operator supplies dedicated test clones and
access, installs this checker via the deployment check role, and records:

1. S2: normal snd-check, sampled UE traffic, loss/RTT, get_checks JSON bytes and
   agent evidence delivery without output_limit_exceeded.
2. S3: internal traffic, gateway reachability, measured 100% external loss on ims
   and successful isolation, with failures/timeouts distinguished from loss.
3. More than 64 UEs: explicit sample coverage and no missing-session claims for
   unselected UEs, including multiple DNNs and time-budget exhaustion.

The private deployment request must use the actual spec/revision, IDs and VM
inventory. Run `python -m worker.diagnosis --request /private/request.json
--checks-only` for production SSH collectors, then the model path if configured.
Measure the raw get_checks and bounded evidence separately. Tests use controlled
transport; no clone/Skynet success is claimed.

### Dependent PR compatibility

This removes the old peer CLI modes, request flag, transport/collector method,
model tool and `ping`/`ue_connectivity` evidence identities. Later branches must
rebase and remove their PingQuery imports, ping metadata, initial peer dispatch,
queue/API/UI flags and dedicated validation probes, using get_checks instead.
Old request JSON containing the removed flag is rejected, not silently ignored.
No dependent branch is changed here. Generic plugins, iperf measurements and
existing RAG code remain intact.

### iperf3 plugin

The MVP includes `iperf__run` for real TCP/UDP measurements between authorized
same-DNN UEs. The caller selects bitrate per stream, duration, parallel streams,
UE pair and forward/reverse direction. Operator configuration bounds aggregate
bitrate, duration, streams and requested traffic volume; the VM lock permits one
test at a time. Defaults and configuration are documented in the
[plugin lifecycle and contract](../worker/diagnosis/plugins/README.md#bounded-iperf3-plugin).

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


PR #95 is rebased onto the current unmerged PR #94 head `a2aaaa1`, preserving
its normal connectivity executor and evidence aggregation. UE-pair authorization
is protocol-independent (`worker/diagnosis/authorization.py`); the removed ping
plugin is not a dependency. iPerf3 IECONNECT errors use the recognized system
error suffix after the legacy or extended connection prefix, matching upstream
[3.16 iperf_error.c](https://github.com/esnet/iperf/blob/3.16/src/iperf_error.c).
Other error categories/timeouts remain unavailable. Optional limits imports and
configuration are isolated inside the iperf path and fail closed.

Existing templates built without iperf3 must be rebuilt or replaced through the
standard template preparation workflow before new clones can offer this plugin.
Older-template deployments and their ordinary checks remain supported; a missing
binary yields only an unavailable iperf test. No live template state was verified.
See [template requirement](proxmox.md#optional-iperf3-template-requirement-pr-95)
and [reproducible S2/S3 acceptance procedure](diagnosis-iperf-validation.md).
