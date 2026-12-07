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
then add a shared plugin registry, ping and iperf plugins, agent integration,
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
