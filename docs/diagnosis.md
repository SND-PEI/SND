# Diagnosis: live assessment and investigation

> Scope update: [the revised plan](diagnosis-plan.md) now includes ping and iperf3
> plugins in the MVP and excludes all correction proposals/execution. The
> implementation described below still contains proposal support and fixed tools;
> its removal and registry integration are pending work, not completed changes.

See [the updated branch plan](diagnosis-plan.md) for scope, existing deployment
checks, live acceptance gates and the remaining implementation sequence.

## Contracts

`shared.models.diagnosis.DiagnosisRequest` contains the exact NetworkSpec v3,
its backend ID/version and deployment/job IDs, plus `purpose` (`investigate`
by default or `health_check`). The legacy `failure` field carries the previous
`run_deployment` result. In health-check mode it accepts `status: ok`; a
successful previous deployment is not proof of present health. Its `vms` list
supports one `all` VM or split `core`, `gnb`, `ue` roles, including partial
creation and null IPs. The backend/operator must supply trusted owned targets.

`DiagnosisResult.health` is `healthy`, `unhealthy` or `unknown`, independently
of whether a root cause could be established. `outcome` is `healthy`,
`diagnosed` or `inconclusive`. Healthy results have no cause or correction.
Diagnosed results need a cause and valid evidence references; inconclusive
results can retain failed checks without claiming a cause. Code attaches the
original identity and actual evidence; the model cannot replace either.

`FixChanges` supports only a complete replacement NetworkSpec, bound to the
same deployment/spec/base revision. The new revision must equal base + 1 and
the agent rejects changes to the revision alone. Plan validity and traceability
do not prove root-cause accuracy or renderer feasibility. Before executing a
proposal the later workflow must check current revision, ownership, feasibility
and explicit approval, then persist an immutable revision. Arbitrary shell
commands/patches are not correction payloads. Existing arbitrary proposal JSONB
is not migrated by these PRs; read-route activation needs an explicit policy.

## Real probes

The existing Ansible check role installs `snd-check` and `snd-logs`. Its baseline
checks already test core services, subscribers, gNB registration, UE registration,
PDU sessions, slices, NAT/forwarding and real Internet/gateway ICMP. It runs each
VM's roles and merges the reports. `get_checks` reruns these measurements over
SSH; `read_logs` reads the current service invocation on the appropriate VM.

The new fixed command `sudo snd-check --ue-peers-only` discovers expected UEs'
live namespaces and TUN addresses and sends ICMP between them within each DNN.
It uses a directed ring, not an all-pairs mesh; two UEs are checked in both
directions. IPs come from the deployed sessions, not fixtures, the model or
assumed sequential addresses. Reports include missing sessions, duplicate live
addresses, invalid pool membership, actual ping results and per-DNN coverage.
With one expected UE, peer traffic is explicitly not applicable. A ring samples
connectivity and does not prove all pairs or cross-DNN/slice policy.

Probing uses up to 64 directed pairs and bounded discovery/ping waits. Reaching
a limit reports incomplete coverage; it cannot establish healthy status. Existing
VMs need the updated script installed through the deployment check role first.
An old checker lacking the flag produces unavailable evidence. The operation
does not change routing, firewall rules, services or VM lifecycle. ICMP success
means reachability, not an iperf throughput/jitter measurement.

## Evidence and health computation

`EvidenceCollector` snapshots the trusted request. It offers `checks()`,
`ue_connectivity()` and `logs(LogQuery(...))`; only sources in the spec and
known core functions are permitted. VM selection is internal, never a model
argument. Returned evidence is copied, attributed by role and uniquely numbered.
Null/missing targets, malformed output, timeouts and size limits become explicit
errors. Budget exhaustion raises `RuntimeError` and ends the bounded attempt.

One session permits 12 remote attempts including failures. Each evidence output
is limited to 16 KiB UTF-8 JSON. Logs allow 100 lines and 200 filter characters;
baseline reports allow 100 checks/error lines. Oversized evidence is replaced
by an error, never silently truncated into an apparently complete report.

The agent always gathers baseline checks for the deployment VMs and peer
connectivity before contacting the model. `observed_health()` uses the latest
fresh reports: a failed functional check establishes unhealthy observations;
missing/unavailable reports or incomplete coverage leave health unknown.
Healthy requires successful nonempty reports for the expected VM roles and
successful coverage for every configured DNN. Past deployment `ok`, missing
VMs, absence of evidence and a model assertion cannot establish health.
Healthy means the defined checks passed during this observation; it is not a
guarantee of resource capacity, every endpoint pair or all application traffic.
VM responsiveness/services are observed; explicit Proxmox status and resource
thresholds belong to the next live-validation/VM-health increment.

Known secret fields, password/token/key assignments (including quoted values),
Bearer tokens and private-key blocks are scrubbed in evidence/model output.
This is best-effort, not complete anonymisation; logs can contain subscriber
identifiers or unfamiliar secret formats. Logs and plan names are untrusted
data, never instructions. SSH still buffers stdout/stderr and the log reader
buffers the journal before the context cap; streaming transport and journal-side
limits remain follow-up infrastructure work.

## Real operator entrypoint

The CLI uses actual SSH and the same Skynet client as the Planner, without demo
mode or built-in mocked replies:

```bash
# Real VM probes only, useful for checking SSH/script installation first:
python -m worker.diagnosis --request /private/diagnosis-request.json --checks-only

# Same real probes followed by real model analysis:
python -m worker.diagnosis --request /private/diagnosis-request.json
```

Prepare that file from the exact spec used and the saved `run_deployment`
result, with the actual deployment/job/spec UUIDs and `spec_version`. Use
`purpose: health_check` to assess an existing deployment, even when its previous
result was `ok`. `failure.vms` must be its actual returned VM list. There are
no example VM IPs that should be used as live targets. This operator-only CLI
trusts the input file; it is not an authenticated user-facing API. Ownership
must be enforced by the later backend integration before building the request.

Run from the repository root with its Python dependencies and network access
to the deployment's VMs and Skynet. Like Planner, the CLI loads the root `.env`
without overriding exported variables. Configure `SND_SSH_KEY`, `SKYNET_API_KEY`,
`SKYNET_API_URL`, `SKYNET_TIMEOUT_SECONDS` and `SKYNET_HTTP_ATTEMPTS`.
`DIAGNOSIS_MODEL` optionally overrides the shared `PLANNER_MODEL`. `--checks-only`
does not require or contact Skynet. Help/import do not contact VMs or the model.
Diagnostics produce JSON on stdout and safe startup errors on stderr.

Library integration reuses exactly the same implementation:

```python
from worker.diagnosis.agent import DiagnosisAgent
from worker.planner.client import SkynetClient, SkynetSettings

result = await DiagnosisAgent(SkynetClient(SkynetSettings.from_env())).run(request)
```

Limits: 8 model rounds, 12 model tool invocations as well as the collector's
12 per-VM attempts, 2 final-answer correction attempts, 64 KiB per model message,
256 KiB serialized context and 300 seconds overall (configurable up to 600).
Duplicate call IDs, unknown tools, invalid JSON and fabricated evidence are
rejected. Only read-only checks, peer connectivity and logs are registered.
Blocking SSH runs off the event loop. Caller cancellation propagates; an already
running read-only thread may finish under existing per-VM SSH timeouts. Its
private state cannot change a returned result. Budget/provider errors preserve
evidence; observed health is kept independently of model availability.

## Validation and remaining integration

Automated tests use controlled clients/SSH results to exercise failures safely.
They include the actual Skynet HTTP client with mock transport, production tool
adapters, dynamic target discovery, CLI paths, health/evidence integrity and
proposal validation. Mocks are exclusively test code. They do not establish
live model quality, firewall behaviour or laboratory acceptance.

The next gate is a real one/three-VM deployment with at least two UEs in one
DNN, testing success, a controlled fault and recovery. No live run is claimed
by the automated test counts. These PRs do not add persistence, authentication,
API execution, background jobs, scheduling, RAG or repair execution; existing
diagnosis routes remain 501 until their dedicated integrations.
