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
future ping/iperf plugins: pass, fail, unavailable, not_applicable, not_run or
partial; targets; detail; optional coverage and measurements with explicit
units. Incomplete/empty coverage cannot pass. Unexecuted tests cannot claim
measurements. Non-finite/negative values and invalid percentages are rejected.
This schema does not implement iperf or judge unconfigured throughput thresholds.
`DiagnosisEvidence.result` may hold this normalized result alongside bounded
raw output, and tool identity includes future ping/iperf evidence names.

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
groups in the spec. Missing targets, timeouts, malformed JSON and oversized
reports become explicit errors. Twelve attempts and 16 KiB per output bound a
session; logs accept at most 100 lines and a 200-character filter. Credential
scrubbing is best-effort; raw SSH/journal capture still buffers before this cap.

`snd-check --ue-peers-only`, installed by the existing Ansible check role,
discovers UE namespaces/current TUN IPs and probes a directed ring in each
DNN. With two UEs it tests both directions; with one, peer traffic is explicitly
not applicable. Missing/out-of-pool/duplicate addresses, failed pings and
incomplete sampling are reported. The command does not change routes or
firewalls. Existing VMs need the updated script. Baseline deployment checks
already test services, subscribers, gNB/UE registration, PDU sessions, slices,
NAT/forwarding and Internet/gateway ICMP. No iperf or registry is installed here.

Each record additionally exposes a normalized `DiagnosticTestResult`. Absent
or invalid reports are unavailable; actual failed checks fail; limited coverage
is partial; a single-UE peer test is not applicable. Original scrubbed output
is retained as evidence. Measurements are not invented from exit codes.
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

Fresh baseline checks run at the start, including the same-DNN ring through
normal snd-check on the UE VM. `DiagnosisRequest.include_peer_checks` and the
peer tool remain compatible ways to request an additional ring refresh; they
are no longer required to obtain baseline peer observations. Health describes
executed checks and coverage, not acceptable loss/RTT, iperf or all-pairs
coverage. A selected probe that is missing/partial cannot establish healthy
coverage. The agent tool list is still explicit; the shared plugin registry
exists for checks/logs. A dedicated ping plugin is deferred for the MVP.
Iperf and agent registry integration remain planned.

The CLI uses actual SSH and, by default, actual Skynet, loading the root `.env`
like Planner without overriding exported variables:

```bash
python -m worker.diagnosis --request /private/request.json --checks-only
python -m worker.diagnosis --request /private/request.json --checks-only --ue-peers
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

## PR #94 review: reuse snd-check pings for the MVP

There is no installed `ping__run` tool or `--ping-json` mode. The normal
`snd-check` now includes the same-DNN directed ring on the UE VM, alongside
its Internet and gateway probes. `get_checks` (and `checks__get_checks`)
therefore receives these observations without an additional ping tool call.
The inherited `--ue-peers-only` mode remains compatible for existing callers;
it is not needed to obtain ring results from normal checks.

Each `ping` and `ue_peer_ping` check includes `measurements`: transmitted and
received packets (`count`), loss (`percent`), and RTT min/avg/max (`ms`) when
iputils provides them. The detail also summarizes these values. `isolated`
checks keep `gateway_measurements` and `internet_measurements` separate.
Unavailable summaries and timeouts produce no invented measurements. In
particular, failure to execute an Internet ping cannot prove isolation.
A reply establishes reachability, including when some packets are lost; it
does not establish acceptable network performance.

The ring allocates up to 64 probes per DNN, discovers sessions across DNNs in
turn, and starts probes across all DNNs before waiting. Discovery and probes
share bounded windows. Missing sessions, incomplete coverage and probes not
started because their time budget expired remain explicit.

No universal loss/RTT thresholds or numeric RAG baselines are introduced.
UERANSIM measurements depend on topology, VM load and where traffic crosses
VMs, and cannot establish mobile radio latency or slice QoS. The agent should
interpret the deployed topology and observed checks, and remain inconclusive
about performance without applicable expectations. Contextual documentation
of normal values is deferred until a concrete scenario requires it.

Follow-up: evaluate QoS per slice or real hardware, including appropriate
measurement points, workload, contextual expectations and throughput probes;
use [PR #94](https://github.com/SND-PEI/SND/pull/94) as the prior prototype.
Before merging, validate the revised checker on disposable S2 and S3 clones:
normal `snd-check` and `get_checks`, same-DNN rings, Internet/gateway
isolation, measured loss/RTT, and interrupted/expired probes. Unit tests use
controlled processes and do not replace this laboratory acceptance.
