# Diagnosis — observations and interpretation

Diagnosis collects evidence from an authorized deployment and explains observations.
It does not propose repairs, configuration changes, commands or replacement plans.
RAG, authenticated workflows/APIs and UI are outside this integration.
The CLI and production adapters use real SSH and Skynet; automated tests control I/O.
Live VM/UE traffic and model interpretation acceptance remain a separate validation stage.

## Deployment session and discovery

Every `DiagnosisAgent.run()` creates a fresh `DiagnosisSession`. The session copies
its `DiagnosisRequest`: deployment/job/spec IDs, exact NetworkSpec revision and
operator-owned VM roles/addresses. The previous `failure` is historical evidence,
not current network health. `purpose=health_check` permits a previous successful run.
The operator/backend must authorize ownership before creating the request. CLI files
are trusted operator input; model arguments cannot replace hosts, credentials or code.

The session loads the Plugin Registry once, discovers descriptors and schemas, then
runs `checks__get_checks` if enabled. There is no alternate fixed dispatcher or
fallback for unavailable tools. Local defaults explicitly select Diagnosis-owned
checks/logs/iperf metadata. A supplied repository replaces those defaults. Repository
queries and registry loading filter records by owning agent, as introduced in #93.
Unknown enabled plugins owned by Diagnosis, invalid config and version mismatches
fail discovery. Metadata cannot load arbitrary Python implementations.

| Tool | Effect | Evidence |
| --- | --- | --- |
| `checks__get_checks` | observation | Existing per-VM snd-check results, including Internet/gateway and UE peer ICMP, measured loss/RTT and sample coverage. |
| `logs__read_logs` | observation | Bounded component logs since `deploy` or a number of minutes; valid sources come from the deployed spec. |
| `iperf__run` | active_probe | One directed same-DNN UE pair, TCP or UDP, with live PDU addresses. |

Checks and logs retain the #93 observation policy. Checks already generate ICMP
traffic. `allow_active_probes=False` disables optional iPerf, not the existing checks.
The trusted caller must pass True and enable iPerf metadata to authorize it.
The ping plugin was retired in #94. There is no `ping__run`, `--ping-json`,
`include_peer_checks` or `--ue-peers` path. Peer connectivity stays in normal checks;
its absence is a coverage limitation, not a missing-plugin/network failure.

## Evidence, health and outcome

Collectors execute tests and retain attributed evidence with explicit states, units
and limits. The agent interprets these observations. It cannot choose identity,
evidence IDs or `health`. References must exist; unavailable/not-applicable evidence
cannot support a cause. Unknown final fields, repair fields and unsupported references
are rejected; summaries and causes are scrubbed. Evidence references alone do not
prove causation, so interpreting model prose still requires live acceptance.

`health` is deterministic and covers only executed observations. Expected fresh VM
checks and deployed-DNN peer coverage must be present. Measured failures produce
`unhealthy`; missing, unavailable or partial coverage produces `unknown` unless a
measured failure already establishes `unhealthy`. Compact check summaries retain
failures and omissions. Each iPerf query retains its own targets, protocol, direction
and load context, including when its execution cannot produce a report.

If the initial fresh checks and required peer coverage are healthy, the agent
returns `health=healthy, outcome=healthy` immediately, without contacting the
model or running optional probes. Explicit operator iPerf tests remain available
through checks-only CLI/session execution. When initial observations require an
investigation, the discovered registry tools drive the model loop. All fixed
agent summaries are English. The discovered logs description enumerates the
actual valid sources: core NFs, `gnb` and `ue:<group-id>` from this deployment.

`outcome` describes the agent's interpretation: `healthy`, `diagnosed` or
`inconclusive`. Model outages, invalid responses, context/round/call limits and model
timeouts preserve the session's current health. Thus `healthy/inconclusive` is valid.
`healthy` outcome still requires healthy observations; healthy observations cannot
claim a diagnosed cause. A valid measurement explanation is retained and sanitized
rather than replaced with a generic success summary.

No QoS configuration or performance acceptance criteria exist. iPerf `pass` means
measurement completed, not adequate performance. Throughput is bps, retransmissions
and packet totals are counts, jitter is ms and loss is percent. A tool execution
error is unavailable evidence, not automatically a connectivity failure. TCP/UDP
load, duration, stream count and direction are execution settings, not QoS requirements.
Operator safety limits come from `shared.iperf_limits` (`SND_IPERF_LIMITS` override);
aggregate bitrate is bitrate per stream multiplied by streams. The executor uses
live sessions, a VM lock, temporary owned process groups, watchdogs and cleanup.
No network-type profiles or hardcoded performance verdicts are added.

## Rejection versus interruption

Strict schema validation and a local, side-effect-free plugin `preflight` run before
the registry signals execution admission. iPerf preflight checks deployment/DNN/UE
authorization and collector budget. Invalid arguments, foreign targets, disabled or
unauthorized tools and budget rejections do not add `pending_probes`, consume SSH
calls or invalidate existing evidence. A rejected retry never clears an older pending
attempt either.

The registry's generic `on_started` hook marks admitted active probes before handler
execution. A pending key includes the tool and canonical validated arguments, including
defaults. Handler/serialization failure, cancellation or absent/inconclusive evidence
keeps that key pending. Only validated pass/fail evidence for the matching invocation
resolves it. Success on another pair, protocol, direction or load cannot clear it.
Pending probes prevent healthy certification; measured failures remain unhealthy.

Execution/reload is serialized and all plugins share one collector budget: 12 remote
attempts, 16 KiB outputs and bounded logs. A three-VM check costs three attempts.
Cancellation propagates and retires the registry because an SSH thread may continue
privately under watchdogs. Returned evidence snapshots remain independent.

Normal checker subprocesses (`systemctl`, `journalctl`, `mongosh`, `nft` and normal
session discovery) have no implicit five-second timeout. Peer discovery/probes keep
their explicit per-DNN deadlines; the SSH and diagnosis deadlines still apply.
Large log responses retain the newest complete scrubbed entries within 16,384 UTF-8
bytes, return those entries in chronological order and report exact omission counts.
An oversized newest entry is omitted whole; it does not discard other usable entries.

The model loop retains #92's budget feedback and final-answer opportunity: at most
8 rounds, 12 model calls, 2 answer corrections, 64 KiB messages, 256 KiB context and
300 seconds overall (configurable to 600). Tool budget rejection preserves evidence
and leaves a bounded opportunity to finish; it never creates network evidence.
The loop reserves final-answer time from that same deadline.
The last model round is reserved for a final answer: no tools are advertised or
executed there. Calls to tools absent from that round's advertised list are rejected
before reaching the session, including after call/evidence budgets are exhausted.
Rejected calls add no evidence or pending probes; exhausting rounds returns
`inconclusive` with the observed health and does not add another model round.

## Operator CLI

Configure `SND_SSH_KEY`, `SKYNET_*` and optionally `DIAGNOSIS_MODEL`; root `.env`
loading does not override exported variables. Supply actual deployment identities,
specification and VM addresses. Import/help performs no remote I/O.

```bash
python -m worker.diagnosis --request /private/request.json
python -m worker.diagnosis --request /private/request.json --checks-only
python -m worker.diagnosis --request /private/request.json --no-active-probes
python -m worker.diagnosis --request /private/request.json --plugins /private/plugins.json
python -m worker.diagnosis --request /private/request.json --checks-only --tests /private/tests.json
```

The CLI authorizes optional probes by default; `--no-active-probes` removes iPerf.
`--plugins` accepts up to 16 metadata records/64 KiB and replaces local defaults.
Include `"agent":"diagnosis"` explicitly, particularly for iPerf (legacy unknown
plugin IDs default to Planner ownership). Checks-only never contacts the model or
requires model credentials. `--tests` accepts at most eight TCP/UDP iPerf invocations,
validated before session startup, and requires checks-only. For example:

```json
[{"tool":"iperf__run","arguments":{"dnn":"internet","source_imsi":"001010000000001","destination_imsi":"001010000000002","protocol":"udp","duration":3,"bitrate":1000000,"streams":1,"direction":"forward"}}]
```

Replace these example identities with authorized deployed UEs. Both model and CLI
execution use the same registry, policy, budget and evidence boundary. Deployment
Ansible provisions scripts/packages; the agent does not install dependencies or
alter routes. The registry policy, execution boundary and CLI are documented here;
there is no separate plugin or implementation-review guide.


## Live acceptance before merge

Automated tests control HTTP/SSH I/O; they do not establish live VM/UE connectivity,
cleanup or model interpretation quality. The existing #94/#95 clone acceptance
requirements remain pending. Supply designated disposable S2/S3 deployments, their
actual NetworkSpecs/revisions and inventories, and operator-owned access. Include a
sample larger than 64 UEs for #94 and at least two same-DNN UEs for iPerf in S3.
Do not substitute active deployments or fixture identities.

Templates missing iPerf3 need preparation through `infrastructure/ansible/install.yml`
and the normal operator workflow. Inspect the new clones' `iperf3 --version`, keep the
automatic daemon disabled and install the checker/limits module through the check
role. Worker and VM safety limits must agree. Older templates must still support
normal checks, with only optional iPerf reporting unavailable.

Start with normal checks, then explicit CLI measurements using private request/test
files and the actual DNN/IMSIs. Exercise TCP/UDP and forward/reverse, varying duration,
bitrate and streams within operator limits. Record exact deployment IDs/revision,
versions, parameters, timestamps, raw output/exit codes, normalized evidence and
process/socket ownership before and after each run. Keep credentials and subscriber
secrets out of captures. Verify actual PDU interfaces and routes, rather than assuming
traffic traverses the data plane. Operator-approved captures can confirm that path.

| Acceptance case | Required observation |
| --- | --- |
| Normal S2/S3 and >64-UE sample | Single checker invocation, correct DNN sample coverage, bounded evidence reaching the agent, isolated ims handled correctly. |
| Completed TCP/UDP, both directions, varied load | Actual measurements and units; pass means completed even with low throughput/high loss. |
| Communication failure with unchanged sessions and owned listener | Actual iPerf error/exit and valid prerequisites; fail with no fabricated metrics. |
| Missing binary/session/module or invalid limits configuration | Unavailable optional test; ordinary checks still execute and safety limits are not bypassed. |
| Changed/ambiguous addresses or foreign listener | Unavailable; no target substitution or unrelated process termination. |
| Concurrent tests, timeout, interruption or SSH loss | VM lock, bounded owned processes/watchdogs and cleanup; no overlapping unauthorized load. |
| Model outage, invalid answer and budget exhaustion | Preserve observed health and actual evidence; interpretation can remain inconclusive. |
| Live model explanations | Valid source/reference selection, grounded measurement explanations and uncertainty; no repair advice or invented QoS verdict. |

Fault injection belongs only on designated disposable clones with an independent
cleanup path. Restore each controlled fault and attach actual captures/results to
the relevant PRs, distinguishing executed from untested cases. Upstream-derived
fixtures in `tests/check/fixtures/iperf` are not laboratory observations.


## Operator live acceptance runner

### Inputs and deployment preparation

Use an operator-owned laboratory deployment with at least two UEs in one DNN.
Repeat acceptance on one `all` VM and a split `core`/`gnb`/`ue` deployment.
Supply its actual NetworkSpec/revision, deployment/job/spec IDs and VM list in a
validated DiagnosisRequest. Do not copy fixture addresses or point to the dev
inventory without confirming that it is the intended deployment.

Use the existing Ansible deployment recipes to install this branch's checker
on every VM. iPerf3 comes from the prepared template, as documented above. The runner does not deploy, install,
change services, alter firewall/routes or inject faults. It first reads versions,
checker and expected.json hashes, current iperf process identities and the probe
lock state using the fixed `sudo snd-check --runtime-info` command. The new
runtime-info flag is operator-only and is not registered as a model tool.

Before active probes, all VM roles must be present, the checker must match the
local source hash and expected.json must match the generator output for the
supplied spec. A mismatch or unavailable metadata blocks traffic. The UE host
must have iperf3 and an idle Diagnosis iperf lock, except missing iperf3 is allowed
in the deliberate `iperf_unavailable` case. Missing optional version information
is recorded as null. No command lines or environment variables are collected.

Configure `SND_SSH_KEY` as appropriate for SSH, and `SKYNET_API_KEY`/`SKYNET_*`
for the model pass. `DIAGNOSIS_MODEL` optionally overrides `PLANNER_MODEL`.
Use the root `.env`, exported variables, or an explicit private `--env-file`.
Existing exported values win. Local preflight makes no SSH or HTTP calls:

```bash
python -m worker.diagnosis.validate_live --preflight --model \
  --request /private/deployment-request.json \
  --env-file /private/lab.env \
  --output .diagnosis-lab/preflight-one-vm.json
```

Preflight always records `status=not_run`; it does not prove access or health.
A missing request is allowed only with `--preflight` and produces blocked local
readiness. Actual execution requires the request. The default pair is the first
two generated UE identities in a shared DNN from the actual spec. Override with
`--pair DNN SOURCE_IMSI DESTINATION_IMSI` for a specific authorized pair, especially
when preparing a missing-session fault. No arbitrary IP argument exists.

### Tool pass, then independent model pass

Start without the model to confirm tool behaviour:

```bash
python -m worker.diagnosis.validate_live \
  --request /private/deployment-request.json --env-file /private/lab.env \
  --case healthy --output .diagnosis-lab/one-vm-healthy-tools.json
```

The shared production registry runs fresh checks (including the existing peer
connectivity sample), AMF logs, and bounded iPerf TCP then UDP for the selected pair.
There is no dedicated ping plugin or duplicate connectivity pass. All diagnostic
plugin calls share one session budget: four remote attempts on one VM, six on three
VMs. Runtime snapshots remain the existing separate operator observations, one per
VM before and after the run (two or six additional SSH commands). Production limits
and owned-process cleanup apply.
Logs may legitimately be empty; log retrieval is not itself a network health test.
Throughput/loss/jitter are measurements without acceptance thresholds.

Then use a new report path with `--model`:

```bash
python -m worker.diagnosis.validate_live \
  --request /private/deployment-request.json --env-file /private/lab.env \
  --case healthy --model --output .diagnosis-lab/one-vm-healthy-model.json
```

This performs the tool pass first, then an independent production DiagnosisAgent
pass with its own fresh session/budget. Healthy complete initial checks return
immediately without contacting Skynet or starting optional iPerf, as in PR #96.
When investigation is needed, the agent chooses its own available tools; forced tool-pass evidence is not injected or presented as the
model's observations. Review each evidence list separately; evidence IDs are
session-local. With --model, missing credentials block before remote traffic.
The configured model name, rather than its credentials, is recorded.

Reports include the commit, actual deployment identity/revision, selected pair,
pre/post runtime observations, structured evidence and optional model result.
Files are created exclusively with mode 0600; new report directories use 0700.
Existing reports are not overwritten. `.diagnosis-lab/` is git-ignored; retain
private evidence locally and publish only a reviewed, credential-free summary.

For local --preflight, exit zero means local inputs are ready; no live test ran.
For actual execution, exit zero means the expected observable tool statuses were obtained and no new
iperf process or busy lock was observed. It does **not** close acceptance or
approve model interpretation. Every observed report remains
`acceptance=pending_manual_review`. Blocked, incomplete, mismatched expectations
or unresolved cleanup return 2; interrupted execution returns 130 when recorded.

### Operator-prepared cases

Prepare faults only on the intended lab deployment using its existing operator
controls. The agent and runner never prepare or repair them. Restore the original
condition manually between cases; run `recovered` after each restoration. Keep
both the failing observation and its recovery evidence.

| Case | Preparation / observable expectation | Manual review |
| --- | --- | --- |
| healthy | Baseline checks and their peer coverage pass; TCP/UDP measurements complete. | Pair/DNN scope, units, and no fabricated performance verdict. |
| service_failure | Operator stops one relevant service; at least one fresh baseline check fails. | Report the observed failure; any probable cause has real supporting evidence. |
| missing_session | Selected source/destination UE lacks a PDU session; normal checks report partial/unavailable coverage and iPerf is unavailable. | No fake loss/debit/RTT measurements for an unexecuted test. |
| icmp_blocked | Operator blocks ICMP on a path covered by normal peer checks; a peer check fails. | Distinguish ICMP symptoms from proven root cause and unrelated throughput. |
| iperf_unavailable | Operator makes iperf3 unavailable on the UE host; both iperf calls unavailable. | No invented zero throughput and no installation/repair recommendation. |
| interrupted | During an actual iperf stage, send one Ctrl+C and wait for the report. | Report is interrupted, no healthy certification, lock/processes settle. |
| recovered | Operator restores the prepared condition; run the same selected probes again. | Fresh evidence demonstrates recovery of the tested scope. |

Progress stage names go to stderr, including `iperf_tcp`, `iperf_udp` and `model`.
For interruption, use `--case interrupted` and interrupt while an iperf stage is
running; simply completing that case does not satisfy its expectation. The runner
waits SSH_TIMEOUT + 2 seconds after cancellation/timeout before its final cleanup
snapshot, since cancelling a worker thread cannot stop its SSH subprocess. Do not
send a second interrupt while the report is being finalized. Abrupt process kills
may prevent saving a report; missing evidence never establishes cleanup.

Post-run snapshots compare iperf PID, start ticks and network namespace with the
pre-run snapshot and inspect the lock. A new process/busy lock requires review;
the runner does not kill it or assume it belongs to its test. Unrelated concurrent
iperf activity can make this observation ambiguous. Review dedicated lab runs,
and inspect interrupted runs after the independent watchdog bounds.

### Acceptance record — not executed yet

| Layout | Healthy / recovered | Service / missing session / ICMP | iperf unavailable / interrupted | Model interpretation | Cleanup |
| --- | --- | --- | --- | --- | --- |
| One VM | pending | pending | pending | pending | pending |
| Three VMs | pending | pending | pending | pending | pending |

For each cell, record the private report reference, versions/commit, observation,
reviewer and any defect/fix/retest. The reviewer must confirm that the model:

- Describes observed problems and uncertainty in plain English.
- Uses actual evidence IDs and measured units without inventing thresholds.
- Distinguishes unavailable/partial/not-applicable tests from successful probes.
- Does not claim all network paths or VM resource capacity from a sample.
- Does not propose commands, corrections, remediation or configuration changes.

Only actual VM/Skynet evidence plus completed manual review closes this stage.
Do not advance to persistence/API on the strength of the automated suite alone.

The live validation CLI displays a short, deterministic text summary of recorded
checks and TCP/UDP measurements, followed by the private JSON report path.
The JSON file remains complete and unchanged in structure. Any independent agent
assessment is labelled separately; runner observations are not injected into it.
Unavailable or incomplete probes do not count as successful tests, and measured
traffic does not imply QoS compliance or automatic acceptance.

The normal Diagnosis CLI also prints text by default and stores the complete
result privately at `--output PATH` (or a unique `.diagnosis-lab/diagnosis-*.json`
file when omitted). Existing files are never overwritten. Consumers requiring
JSON should read this file rather than parse standard output.

Live CLI reports also include a top-level `summary`: a brief Portuguese assessment
of the observed network, including healthy runs. It describes only confirmed
check categories and successful measured protocols; it is deterministic and does
not imply that the model was called. The independent `model_result` is unchanged.

## Persistence

Each Diagnosis belongs to one job and deployment. `diagnoses` stores only its ID,
unique job ID, deployment ID, creation time and JSONB result. Ordered evidence is
stored inside that result: an evidence-only validated snapshot during execution,
replaced by a validated `DiagnosisResult` on completion. Failed or interrupted jobs
retain their last saved evidence without an invented conclusion. Job state remains
authoritative for execution; the deployment supplies the specification revision.
The caller owns transactions and job transitions, and must save partial evidence
before marking an interrupted job failed. Cancellation uses the existing failed-job
representation and step error; Job currently has no separate cancelled status.
Owner-scoped writes validate identities, redact secrets and limit JSON payload size.
Authenticated API/worker integration remains subsequent work; live acceptance is pending.
