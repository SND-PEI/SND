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

Baseline checks include Internet/gateway ICMP. Additional same-DNN UE traffic
uses dynamically discovered namespaces and current TUN IPs. Initial peer probes
are selected with `DiagnosisRequest.include_peer_checks` (default `false`) or
CLI `--ue-peers`; the model can also request the peer tool when relevant.

```bash
python -m worker.diagnosis --request /private/request.json --checks-only --ue-peers
```

The peer checker probes a directed ring within each DNN. Two UEs are checked
both ways; a single UE is not a successful peer-traffic test. Missing sessions,
out-of-pool/duplicate addresses and incomplete coverage are explicit. A selected
probe that is unavailable or partial cannot establish healthy coverage.

## Limits and failure handling

Defaults are eight model rounds, twelve model tool calls, twelve remote
collection attempts, two invalid-answer corrections, 64 KiB per model message,
256 KiB serialized context and 300 seconds overall. The agent's timeout can be
configured up to 600 seconds. A three-VM check consumes three remote attempts.
Existing SSH limits bound individual remote calls. Cancelling an asyncio task
cannot terminate an already running SSH worker thread; that operation may finish
under its existing transport timeout.

There is no iperf execution or configured performance acceptance threshold in
this implementation. Diagnosis does not expose authenticated API execution or
persist diagnosis results here; existing placeholder diagnosis routes return
501. These limits must not be interpreted as implemented measurements or services.

Automated tests use controlled transports. Before merge, live model acceptance
must cover a healthy and a failing deployment, valid log-source selection,
evidence references, validation feedback, budget exhaustion and execution within
the overall deadline. Automated results do not establish live network access or
model causal accuracy.
