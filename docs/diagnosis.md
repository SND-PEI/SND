# Diagnosis — observations and interpretation

Diagnosis collects evidence from an authorized deployment and explains observations.
It does not propose repairs, configuration changes, commands or replacement plans.
RAG, persistence, authenticated workflows/APIs and UI are outside this integration.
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


The CLI prints a deterministic English assessment of the recorded checks and
TCP/UDP measurements, alongside the agent summary when present. A healthy result
only covers the executed checks; an iPerf pass means the measurement completed,
not QoS compliance. Unavailable or incomplete tests are not presented as successes.

The complete JSON result is saved privately at `--output PATH`, or a unique
`.diagnosis-lab/diagnosis-*.json` path when omitted. Files use mode 0600; newly
created report directories use 0700. Existing files and symlinks are never
replaced, and sensitive fields are scrubbed. `.diagnosis-lab/` is git-ignored.
Read the exported file for structured results instead of parsing stdout. Export
does not change the agent/checks-only result schema or replace the agent summary.
A zero CLI exit code means execution and export completed, not that the network
is healthy or that live acceptance has been approved.


## Live acceptance before merge

Automated tests control HTTP/SSH I/O; they do not establish live VM/UE connectivity,
cleanup or model interpretation quality. The Flux observations recorded below cover
part of the acceptance matrix; other cases remain unverified in that report.
For further acceptance, supply designated disposable S2/S3 deployments, their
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


### Recorded Flux validation

On 2026-12-11, Mário reported live validation with the PR #97 branch on Flux,
without a separate validation runner ([PR comment](https://github.com/SND-PEI/SND/pull/97#issuecomment-7626356215)):

| Observation | Reported result |
| --- | --- |
| S3 with two UEs per DNN | Deployment succeeded; 34/34 checks and peer ring 4/4. |
| Healthy network | `healthy` in 11 seconds, without calling the model. |
| AMF stopped manually, real model | `unhealthy`; cause identified as AMF termination after SIGTERM, supported by checks and AMF/NRF logs; no invented cause or repair proposal. |
| Explicit iPerf using `--checks-only --tests` | TCP 1.05 Mbit/s with zero retransmits; UDP 1.00 Mbit/s with 0% loss. |

These are operator-reported results, not tests rerun during the runner removal.
The comment does not establish both VM layouts, >64-UE sampling, reverse/varied-load
measurements, missing sessions, ICMP blocking, unavailable iPerf, concurrent probes,
interruption/SSH loss, cleanup/recovery, or model interpretation of iPerf metrics.
Keep those cases open until actual observations and manual review are recorded.

### Repeat acceptance with the production CLI

Use the normal Diagnosis CLI for checks, explicit TCP/UDP measurements and the
agent's independent assessment. The separate laboratory runner has been removed.
Use private files containing the actual deployment request and authorized UE pairs:

```bash
python -m worker.diagnosis --request /private/request.json --checks-only \
  --output .diagnosis-lab/checks.json
python -m worker.diagnosis --request /private/request.json --checks-only \
  --tests /private/tests.json --output .diagnosis-lab/iperf.json
python -m worker.diagnosis --request /private/request.json \
  --output .diagnosis-lab/diagnosis.json
```

Include separate TCP and UDP entries in the tests file to measure both protocols.
Each invocation collects fresh evidence. Healthy initial checks return immediately
without calling the model or running optional iPerf; when investigation is needed,
the agent chooses its tools. Explicit-test evidence is not injected into that run.
Logs remain available through the agent's registry. The CLI does not inject faults
or restore services; prepare and restore controlled faults manually on designated
laboratory deployments, recording fresh recovery evidence.

The removed runner's automatic checker/expected.json hash gates and pre/post
process snapshots are not part of the CLI. Record deployment identity/revision, checker and package
versions and process/socket ownership separately when reviewing live acceptance.
The existing iPerf authorization, safety limits, VM lock, watchdogs and owned-process
cleanup remain in the production tools. On interruption, the CLI may exit without
a JSON result; verify cleanup after the remote watchdogs settle. A missing report
is not evidence of cleanup or success.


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


## API and shared jobs workflow

Authenticated owners can POST `/deployments/{id}/diagnoses` with `{}`, list
`/deployments/{id}/diagnoses`, read `/diagnoses/{id}`, and POST
`/diagnoses/{id}/cancel`. Only running or failed deployments with a valid real
`nodes` inventory are eligible. Failed deployments use `investigate`; running
ones use `health_check`. Clients cannot supply VM addresses or specification data.

This branch depends on #109's shared `worker.jobs` infrastructure and `nodes.vmid`.
Run `PYTHONPATH=.:backend python -m worker.jobs`; there is no separate Diagnosis
queue. The shared claim uses job status/type and SKIP LOCKED. Diagnosis runs outside
long database transactions and saves append-only evidence after completed tools.
Job inputs capture the revision and inventory at enqueue; execution revalidates
them against the owned deployment and nodes. Changed context fails closed.
Duplicate active requests are rejected under a deployment lock. Cancellation uses
job status `failed` and step error `cancelled`, preserving evidence; it does not
stop the worker. Run exactly one shared worker. On startup, its single recovery
pass fails all interrupted running jobs, including Diagnosis, irrespective of age.
Interrupted Diagnosis jobs retain their evidence and expose step error
`execution_failed`; pending and terminal jobs remain untouched. Recovery does not
run during idle polling or allocate an async engine. The async engine is created
only for an actual Diagnosis job and disposed after it finishes. Remote
SSH/watchdogs still bound admitted probes. Multiple workers require an ownership
and lease protocol before this startup policy can be changed safely.
Live acceptance of this API/worker flow remains separate from automated mocks.

## Diagnosis in the chat

After a deployment reaches `running` or `failed` and has a usable VM inventory,
its card in the original conversation offers **Diagnostic**. Clicking it creates
one Diagnosis job; completing a deployment never starts Diagnosis automatically.
The queued/running indication and the final summary and probable cause appear
inline in the same assistant message. The chat shows only network health and a
brief probable cause (or a short confirmation when healthy). The full summary,
evidence, measurements and references are available through the authenticated
**View report · MD** action; generating a report reads the stored attempt and
never reruns Diagnosis. Unknown health is displayed as undetermined. There is no separate Diagnosis page, tab,
deployment picker or JSON dashboard.

The chat reads existing attempts from the owned deployment API, so reloading or
reopening a conversation restores its latest result or resumes monitoring an
active attempt without creating another job. Repeated clicks are disabled during
submission/execution. A failed status request retries retrieval, not execution;
an ambiguous submission is reconciled with the existing attempts. The chat sends
`with_rag: false`; the API and CLI retain their explicit RAG authorization options.


## Optional documentary retrieval

Diagnosis reuses the Planner RAG index, chunker, embeddings and `RagPlugin`.
It does not build an index on startup or silently switch embedding providers.
By default documentary retrieval is disabled. `--withrag` authorizes selective
model-chosen `rag__search` calls; it does not force an initial search from failed
check names. That strategy was removed because names alone miss log/metric context
and spend retrieval budget even when an explanation needs no documentation.
Healthy checks return without model or retrieval calls. `--checks-only` never
contacts either service, even with `--withrag`.

CLI precedence: explicit `--withrag`/`--no-rag`, then
`DIAGNOSIS_RAG_ENABLED=true`, otherwise disabled. The programmatic agent defaults
to `allow_rag=False`; it does not read that variable. Plugin metadata must also
allow an enabled Diagnosis-owned `rag` plugin. Authorization cannot override a
disabled/absent plugin, and enabled metadata cannot override missing authorization.
The authenticated API accepts `{"with_rag": true}` (default false) and saves this
choice in the job input; worker environment does not override the queued choice.

```bash
python -m worker.diagnosis --request /private/request.json --withrag
python -m worker.diagnosis --request /private/request.json --no-rag
python -m worker.diagnosis --request /private/request.json --checks-only
```

Each session permits at most four searches, three sections per search, a 512-character
single-line query, bounded 16 KiB responses and a maximum 10-second embedding request
timeout, within the agent's overall budget. Queries should be generic technical
questions rather than copied logs, credentials or subscriber identities; recognized
secrets are scrubbed before retrieval. Retrieved text is untrusted reference data.
Validated source IDs and citations remain separate from real evidence and cannot
establish a cause or change deterministic health. Sources persist inside the JSONB
result, without a second database column. Unavailable/stale indexes or embeddings
produce a tool error and an explicit limitation, retaining available observations.

To prepare an index explicitly, use the existing `python -m worker.rag.index`
with `IT_EMBEDDING_*` and a private `RAG_INDEX_PATH`. Do not rebuild a shared index
without authorization. Automated tests use controlled retrieval/model responses;
real embedding relevance and model-quality comparisons remain separate acceptance.

## Knowledge corpus and retrieval evaluation

The existing Markdown corpus now includes an observation inventory, core/session
symptom correlations, ICMP/coverage interpretation and TCP/UDP measurement semantics
in `worker/rag/knowledge/snd_diagnosis_*.md`. Each level-two heading becomes a stable
source chunk. Official Open5GS 2.8.0 and UERANSIM 3.3.0 sources were consulted with
ESnet, Linux kernel/iputils and RFC references; references appear with each topic.
iPerf packages are not version-pinned; fixtures do not certify deployed versions.
3GPP TS 23.501/24.501 pages could not be retrieved during this review, so no complete
NAS cause-code mapping or specification-conformance claim is made. Mario's nine
break tests have not been independently reproduced; no unseen log signatures were
invented. Examples in the corpus are explicitly illustrative.

Planner `RagPlugin` excludes `snd_diagnosis_` sources by default, reusing existing
vectors; Diagnosis explicitly includes them. Corpus changes invalidate the shared
index hash: prepare a new index explicitly in a separate path before selecting it.
No shared or production index was rebuilt. The offline test builds an isolated
TF-IDF index and checks eight symptom/metric queries against expected top-three
source files, plus source identity, chunk size and Planner-domain separation.
This is lexical/document coverage, not semantic embedding acceptance. Controlled
agent tests cover no-RAG/default/healthy, selective/unused retrieval, unavailable
search, invalid citations and provider failure. No real model comparison with and
without RAG has been run; that still requires separate authorization and review.


### Compact causes and detailed report

New diagnoses provide `probable_causes`: one short clause for each independently
evidenced problem. The chat preserves all of these clauses; older records without
this optional field retain their original cause text instead of losing later
sentences. Healthy and inconclusive results cannot claim probable causes.
The Markdown report opens formatted in a modal over the chat, with a `.md` download option.
The report presents the recorded tests and measurements, then the stored detailed
analysis and supporting evidence references, ending with a concise report summary.
Export does not invoke the model again. While an attempt runs, the chat shows only
its progress message, consistent with #113; raw checks remain in the report.

The downloadable Markdown preserves ordinary punctuation in timestamps, UUIDs,
addresses and prose. Evidence JSON is included once under its evidence heading;
there is no duplicate dump of the full record. Unknown health is presented as
**undetermined** in both the chat and report.
