# Diagnosis live acceptance

## Current status

The runner and procedure are implemented. **Live acceptance is pending.**
The current workspace has no identified deployment DiagnosisRequest and no
configured Skynet credentials. Local preflight returned `not_run`, with
`deployment_request_missing` and `skynet_configuration_missing_or_invalid`.
No VM connection, live network traffic or model request was performed here.
The private local preflight report is `.diagnosis-lab/preflight-live-validation.json`.
Automated tests of this runner use controlled I/O and do not close this stage.

## Inputs and deployment preparation

Use an operator-owned laboratory deployment with at least two UEs in one DNN.
Repeat acceptance on one `all` VM and a split `core`/`gnb`/`ue` deployment.
Supply its actual NetworkSpec/revision, deployment/job/spec IDs and VM list in a
validated DiagnosisRequest. Do not copy fixture addresses or point to the dev
inventory without confirming that it is the intended deployment.

Use the existing Ansible deployment recipes to install this branch's checker
on every VM and iperf3 on the UE host. The runner does not deploy, install,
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

## Tool pass, then independent model pass

Start without the model to confirm tool behaviour:

```bash
python -m worker.diagnosis.validate_live \
  --request /private/deployment-request.json --env-file /private/lab.env \
  --case healthy --output .diagnosis-lab/one-vm-healthy-tools.json
```

The shared production registry runs fresh checks, AMF logs, measured ping in both
pair directions, and bounded iperf TCP then UDP. If include_peer_checks was already
requested, the normal initial ping ring also runs. All diagnostic plugin calls use the same session
budget: typically six remote attempts on one VM, eight on three VMs, plus one if
the initial ring is selected. Runtime snapshots are separate operator observations,
one per VM before and after the run (two or six additional SSH commands). Production limits and owned-process cleanup apply.
Logs may legitimately be empty; log retrieval is not itself a network health test.
Throughput/loss/jitter are measurements without acceptance thresholds.

Then use a new report path with `--model`:

```bash
python -m worker.diagnosis.validate_live \
  --request /private/deployment-request.json --env-file /private/lab.env \
  --case healthy --model --output .diagnosis-lab/one-vm-healthy-model.json
```

This performs the tool pass first, then an independent production DiagnosisAgent
pass against Skynet with its own fresh session/budget. The agent chooses its own
available tools; forced tool-pass evidence is not injected or presented as the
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

## Operator-prepared cases

Prepare faults only on the intended lab deployment using its existing operator
controls. The agent and runner never prepare or repair them. Restore the original
condition manually between cases; run `recovered` after each restoration. Keep
both the failing observation and its recovery evidence.

| Case | Preparation / observable expectation | Manual review |
| --- | --- | --- |
| healthy | Baseline checks pass; both selected ping directions reply; TCP/UDP measurements complete. | Pair/DNN scope, units, and no fabricated performance verdict. |
| service_failure | Operator stops one relevant service; at least one fresh baseline check fails. | Report the observed failure; any probable cause has real supporting evidence. |
| missing_session | Selected source/destination UE lacks a PDU session; ping partial/unavailable and iperf unavailable. | No fake loss/debit/RTT measurements for an unexecuted test. |
| icmp_blocked | Operator blocks ICMP on a selected path; measured ping failure. | Distinguish ICMP symptoms from proven root cause and unrelated throughput. |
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

## Acceptance record — not executed yet

| Layout | Healthy / recovered | Service / missing session / ICMP | iperf unavailable / interrupted | Model interpretation | Cleanup |
| --- | --- | --- | --- | --- | --- |
| One VM | pending | pending | pending | pending | pending |
| Three VMs | pending | pending | pending | pending | pending |

For each cell, record the private report reference, versions/commit, observation,
reviewer and any defect/fix/retest. The reviewer must confirm that the model:

- Describes observed problems and uncertainty in plain Portuguese.
- Uses actual evidence IDs and measured units without inventing thresholds.
- Distinguishes unavailable/partial/not-applicable tests from successful probes.
- Does not claim all network paths or VM resource capacity from a sample.
- Does not propose commands, corrections, remediation or configuration changes.

Only actual VM/Skynet evidence plus completed manual review closes this stage.
Do not mark acceptance complete on the strength of automated tests alone. Separate
persistence/workflow development may proceed when explicitly requested, while
this acceptance matrix remains pending.
