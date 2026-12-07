# Diagnosis contract v1

This is the first iteration, based on `dev` after merged PRs #85 (backend),
#86 (Planner / NetworkSpec v3) and #88 (one or three deployment VMs).
It defines data only: no LLM invocation, SSH, persistence, approval or repair
execution is introduced. Existing diagnosis/proposal routes still return 501.

## Worker handoff

`shared.models.diagnosis.DiagnosisRequest` carries backend UUIDs for the
deployment, producing job and specification, the exact `spec_version`, its
validated NetworkSpec v3 snapshot and `failure`. The snapshot's `revision`
must equal `spec_version`. The caller must load these from an owned deployment,
not accept arbitrary hosts or snapshots from a client or the model.

`failure` accepts the result of `run_deployment` unchanged for `deploy_failed`
and `not_working`: `status`, `failed_step`, `checks`, `error_lines`, and
`vms: [{role, vmid, ip}]`. A successful `ok` result is not a diagnosis trigger.
Roles are `all` for one VM or `core`, `gnb`, `ue` for split deployments.
Empty or partial VM lists and null IPs are allowed because VM creation or
lookup can fail. Duplicate VM IDs/roles and mixing `all` with split roles are
rejected. Legacy top-level `vmid` / `ip` are rejected.

Checks retain the existing snd-check JSON dictionaries. A failed check is
not a proven root cause. Tools must resolve targets from the owned deployment's
VM list, handle unreachable/null IPs and route logs by role as PR #88 does.
Validation errors raised before `run_deployment` returns a result belong to
the job's failure handling; do not fabricate VM state for them.

## Agent output

`DiagnosisResult` echoes deployment/job/spec identity and the exact revision.
A `diagnosed` result requires a nonblank cause and references to existing,
uniquely identified evidence. An `inconclusive` result carries a summary and
may retain evidence, but has no cause, cause references or correction.
Evidence records the tool (`deployment_result`, `get_checks`, `read_logs`),
optional VM role/log source and JSON output. References establish traceability;
validation does not establish that the model's reasoning is correct.

A diagnosed result may omit its proposal when no supported repair exists.
The workflow must compare all echoed IDs/version to the original request;
structural validation cannot verify database ownership or prevent stale reads.
Logs are untrusted data and must be bounded and scrubbed before model use or
persistence by the evidence collection integration.

## Corrections

`FixChanges` is the typed representation of `FixProposal.changes` JSONB and
`FixProposalResponse.changes`. Version 1 supports only
`kind: replace_network_spec`: an entire validated `proposed_spec`, a nonblank
`reason`, `deployment_id`, `spec_id` and `base_version`. Its revision must be
exactly `base_version + 1`; the result validator also checks its target against
the diagnosed deployment/spec/version. Shell commands and arbitrary patch keys
are rejected. Infrastructure failures that cannot be repaired through a plan
change must produce no proposal.

A proposal is not an approved revision. The later approval/executor workflow
must check ownership, ensure the deployment still uses the base revision,
validate render/deployment feasibility (including supported one/three VM
layouts), persist the new immutable revision, and enforce explicit approval
before executing it. Approval status remains the existing pending/approved/
rejected decision; repair job status records execution independently.
No database migration or conversion of existing JSONB is performed here.
Legacy arbitrary proposal payloads need an explicit migration policy before
proposal read routes become operational.

## Iterations and integration gates

Each branch is created from updated `dev` after the preceding PR is merged.

1. `feature/diagnosis-contracts`: this handoff, validators and boundary tests.
2. `feature/diagnosis-evidence`: bounded checks/log collection with error handling.
3. `feature/diagnosis-agent`: tool loop, structured results, call limits and inconclusive exit.
4. `feature/diagnosis-persistence`: repositories and owned read API for results/evidence.
5. `feature/diagnosis-workflow`: async jobs triggered by failures; deduplication.
   Requires the deployment/job integration, whose API routes are currently stubs.
6. `feature/diagnosis-proposal-review`: transactional approval/rejection and repair job creation.
7. `feature/diagnosis-fix-execution`: Executor integration, rechecks and bounded retries.
8. `feature/diagnosis-ui`: progress, evidence, review and repair outcome.

RAG enrichment can follow separately; it is not required for the initial
checks/log-based diagnosis. Tests in `tests/test_diagnosis_contracts.py` cover
both failure statuses, VM layouts/partial failures, JSON round trips through
the API proposal schema, traceability, stale/mismatched targets, invalid v3
plans and unsupported correction payloads.

## Evidence collection (iteration 2)

`worker.diagnosis.evidence.EvidenceCollector` now implements the read-only
collection boundary. Construct one session per diagnosis from a trusted,
owned `DiagnosisRequest`; a model must never construct this request. The
session copies it, so subsequent changes cannot redirect SSH to another VM.

```python
from worker.diagnosis.evidence import EvidenceCollector, LogQuery

collector = EvidenceCollector(request)
checks = collector.checks()  # one attributed report per VM
logs = collector.logs(LogQuery(source="amf", contains="reject", limit=50))
evidence = collector.evidence  # defensive copy, suitable for DiagnosisResult
```

The first evidence item contains the original deployment failure. `checks()`
retains VM attribution instead of merging away failures; null addresses return
error evidence without SSH. An empty deployment returns no fresh check reports,
but keeps its original failure evidence. For logs, only known core functions,
`gnb` and `ue:<group-id>` from this spec are accepted; the collector selects
the VM, uses the current service invocation (`since=deploy`) and passes only
validated query fields to the existing tools. Unsupported sources are rejected
before consuming budget. Missing role/address produces explicit error evidence.

Limits are fixed per session: 12 tool attempts (including failures/missing
addresses), at most 100 log lines per query, 100 checks/error lines per VM,
200 characters in a log filter and 16 KiB of UTF-8 JSON per evidence output.
Checks reserve enough remaining calls for all VMs before starting the batch.
Budget exhaustion raises `RuntimeError`; the future agent must catch it and
finish using the existing evidence, potentially inconclusively. A query model
validation error or unsupported source should be corrected without an SSH call.
No automatic retries are performed. The existing SSH timeout is 30 seconds per
VM call; collection is sequential and an instance must not be shared by threads.

Invalid or oversized tool outputs become explicit error evidence, rather than
silently dropping lines or treating an incomplete report as a successful check.
Timeouts, invalid JSON and unavailable VMs do not prevent gathering evidence
from the remaining VMs. Evidence IDs are unique within the session; returned
objects cannot mutate the session's stored evidence.

Known password/token/key assignments, Bearer tokens, private-key PEM blocks and
sensitive JSON field names are redacted before returning/storing evidence.
This is best-effort scrubbing, not a guarantee of anonymisation: free-form logs
can contain other secrets or subscriber identifiers. The next agent integration
must treat logs as untrusted data, never instructions, and must not send the
raw request or raw tool responses to the model. There is no model invocation or
new database write here.

The evidence byte cap bounds the resulting context, not transport memory:
existing `agent_tools._ssh` still uses `subprocess.run(capture_output=True)` and
`snd-logs` reads its journal before applying the line limit. Streaming transport
limits and journal-side bounded reads remain infrastructure follow-up work.
No live Proxmox/SSH run is required by these tests; routing, failures, budgets,
malformed/large responses, redaction and snapshot isolation are tested with
mocked transport.

## Diagnosis agent (iteration 3)

`worker.diagnosis.agent.DiagnosisAgent` implements the model/tool loop using
the existing Skynet client protocol. It exposes only `get_checks` (no arguments)
and `read_logs` (`LogQuery`). Targets always come from the owned request's
snapshot; no shell, approval, deployment, deletion or repair tool is registered.
RAG, database persistence and automatic deployment triggering remain separate
iterations. The existing diagnosis API endpoints still return 501.

Example worker integration (the caller must load an owned, exact-revision
request; this does not add an authenticated API route):

```python
from worker.planner.client import SkynetClient, SkynetSettings
from worker.diagnosis.agent import DiagnosisAgent

client = SkynetClient(SkynetSettings.from_env())
result = await DiagnosisAgent(client).run(request)
```

This reuses `SKYNET_API_KEY`, `SKYNET_API_URL`, `SKYNET_TIMEOUT_SECONDS`,
`SKYNET_HTTP_ATTEMPTS` and `PLANNER_MODEL`. To use a separate model, explicitly
construct `SkynetSettings(model=..., api_key=...)` and inject its client. The
worker entrypoint is responsible for loading environment configuration; the
agent does not read `.env`, contact a provider or run SSH merely on import.
No new dependency or provider SDK is needed.

Each `run()` has independent evidence, tool IDs, context and budgets. It sends
the validated plan and the collector's scrubbed initial failure, then supplies
only collected evidence as tool feedback. Oversized plans return inconclusive
before contacting the model. Evidence, names and logs are explicitly labelled
as untrusted data in the system prompt. Free-form assistant tool-call content
and raw invalid answers are not replayed; feedback contains generic errors,
not parser exceptions, provider bodies or input values.

The model returns only outcome, summary, cause, supporting evidence IDs and an
optional complete proposed plan/reason. Code attaches deployment/job/spec IDs,
the exact base revision and the collector's actual evidence. Unknown/duplicate
references and references to empty/error evidence are rejected. Diagnosed
results need a cause and evidence; inconclusive results cannot claim a cause
or proposal. A proposal must pass NetworkSpec v3 validation, increment the
revision exactly once and change more than the revision number. Neither
structural validation nor evidence references prove that a causal explanation
is correct; model conclusions remain subject to review. Renderer feasibility,
current-version and approval checks remain mandatory before future execution.

Default ceilings are 8 model rounds, 12 tool invocations (in addition to the
collector's 12 per-VM attempts), 2 invalid-final-answer correction attempts,
64 KiB per model message, 256 KiB serialized message context and 300 seconds
per run. Constructor overrides can lower the count limits; the wall timeout
can be configured up to 600 seconds. Limits count malformed/unknown tool calls
as well as successful calls. Duplicate or malformed tool IDs terminate the
attempt before executing that batch. JSON duplicates, non-finite constants,
Markdown and unknown fields are rejected locally.

Budget exhaustion, timeout, context overflow, invalid final results and known
Skynet failures return a locally constructed inconclusive result preserving
collected evidence and a safe summary. Caller cancellation propagates as
`CancelledError`; programming errors are not disguised as diagnoses. Blocking
SSH collection runs in a worker thread to keep the event loop responsive.
An in-flight thread cannot be forcibly cancelled by asyncio: after a deadline
or cancellation, an already started read-only batch may finish under the
existing 30-second per-VM SSH timeouts. Its private collector is never reused
and later mutations cannot change the returned evidence snapshot. Applications
must account for this when shutting down their thread executor.

Credential scrubbing remains best-effort as described above, and is also
applied to model-generated output. Tests use scripted clients and mocked SSH,
covering tool round trips, unsupported operations, evidence/identity integrity,
proposal validation, correction/round/call limits, timeout/cancellation,
concurrent session isolation and credential handling. Real provider quality
and real network root-cause accuracy have not been evaluated by these tests.
## Revised scope: operational health, not only failure investigation

The request now distinguishes `purpose: health_check` from the default
`investigate`. A health check may start from a previous successful deployment
(`failure.status: ok`). The legacy `failure` field/class name is retained for
compatibility: it is the previous deployment observation, never a fabricated
failure and never proof of current health.

Results include `health: healthy|unhealthy|unknown` (default unknown for existing
consumers) independently of explaining a cause. `outcome: healthy` is added;
it requires healthy observations and has no cause or correction. A known failed
check can yield unhealthy health with inconclusive cause. Only fresh, complete
checks may establish health in the agent integration. Evidence additionally
supports `tool: ue_connectivity` for measured UE-to-UE ICMP probes.

The supported health claim means that the defined checks passed during this
observation, not that every possible functional/performance property is proven.
ICMP is a connectivity check; throughput/jitter testing with iperf is a separate
future capability. Expected communication across DNNs/slices must be defined
explicitly before introducing cross-domain success/isolation tests.

## Live UE connectivity probes (updated iteration 2)

The deployed checker now supports `sudo snd-check --ue-peers-only`. Ansible's
existing check role installs this updated script on both one/three-VM deployments.
Existing VMs must receive the updated script through deployment before use;
an old checker returns an explicit unavailable report, never a healthy result.

The script discovers each expected UE's current network namespace and TUN IPv4
address from the VM. For each DNN it probes a directed ring (A to B, B to C,
C to A; two UEs are probed in both directions). There are no fixture IPs or
simulated replies in production code. Cross-DNN/slice connectivity is not
assumed. Missing sessions, addresses outside the pool, duplicate live addresses,
failed ICMP and incomplete sampling are reported explicitly. A single UE is
reported as not applicable for peer traffic, without inventing a ping result.

`agent_tools.get_ue_connectivity` invokes only that fixed command over real SSH
on the deployment's UE VM. `EvidenceCollector.ue_connectivity()` records the
attributed, bounded report and consumes the shared evidence-call budget. Probe
selection is bounded to 64 directed pairs and a discovery/probe time window;
coverage records identify sampling limits instead of presenting untested UEs
as verified. Baseline `snd-check` remains the deployment's existing service,
registration, PDU, NAT, Internet/gateway and slice verification. Peer probing
is an additional diagnostic operation; it does not change firewall or routing.
