# Diagnosis — informative network assessment

Diagnosis observes the deployed network and explains observed failures. It does
not propose repairs, commands or replacement plans, and has no remediation tools.
The agent, registry, CLI, SSH executors and persistence repository are implemented.
Real VM/Skynet acceptance, authenticated jobs/API wiring and UI remain pending.
Diagnosis API routes still return 501; legacy fix-proposal models are outside
this flow.

## Trusted request and evidence

`DiagnosisRequest` binds NetworkSpec v3 and its exact revision to deployment,
job and spec IDs. The trusted operator/backend supplies the deployment VM list:
one `all` VM or split `core`, `gnb`, `ue` roles, including partial failures and
null addresses. The legacy `failure` field is a previous observation, not proof
of current health. `purpose=health_check` accepts a previously successful deployment.
The CLI trusts the request file. Future authenticated workflow code must enforce
ownership before constructing this context.

`EvidenceCollector` copies the context, executes real SSH tools and attributes
results to VM roles. Logs are limited to known components/groups. Twelve remote
attempts, 16 KiB per output, bounded log lines/filter lengths and best-effort
credential scrubbing apply to every tool. A three-VM check costs three attempts.
Existing generic SSH/journal capture buffers before the collector cap.

Results distinguish pass, fail, unavailable, partial, not_applicable and not_run.
Measurements carry units; missing data is not zero traffic. Returned evidence
is a defensive snapshot. A diagnosis contains health, outcome, summary, optional
probable cause and actual evidence references. Unavailable/not-applicable evidence
cannot support a cause. IDs, evidence and health come from Python, not the model.
Unknown final fields (including repair proposals) are rejected. Prompt rules also
exclude repair suggestions in prose; live model acceptance remains required to
assess interpretation quality, and references alone do not prove causation.

## Discovery and model execution

Each `DiagnosisAgent.run()` creates its own `DiagnosisSession` and deployment-bound
registry. By default the local metadata catalog enables checks, logs, ping and
iperf, using installed implementations, not fake replies. Pass a scoped
`PluginRepository` to replace this catalog; no database metadata scoping is added
here. Unknown enabled plugins/configs or mismatched versions fail discovery.

The programmatic agent/session defaults to `allow_active_probes=False`: only
observation tools are exposed. A trusted caller explicitly passes True to allow
checks (already including ICMP), ping and iperf. Metadata must also enable the
plugin. Planner's observation-only facade remains unchanged. The model cannot
supply plugin code, configuration, SSH commands, hosts or credentials.

The session discovers schemas once and executes initial checks through the
registry when authorized/enabled. `include_peer_checks=True` additionally runs
the measured ping ring via `ping__run`, replacing the agent's old peer-tool path.
Other ping/iperf tests run when the model selects available tools. There is no
mandatory benchmark or attempt to bypass disabled tools. Discovery itself has no
SSH/model side effects. Missing requested initial tools are reported explicitly.

Tools sent to Skynet come from the registry:

| Tool | Purpose |
| --- | --- |
| `checks__get_checks` | Refresh actual per-VM deployment checks, including ICMP. |
| `logs__read_logs` | Read bounded current-invocation component logs. |
| `ping__run` | Measure authorized same-DNN UE pairs/ring with live PDU addresses. |
| `iperf__run` | Measure a directed same-DNN UE pair with bounded TCP/UDP traffic. |

Health requires expected fresh VM checks and selected probes. Measured failures
are unhealthy; absent/partial/unavailable selected observations are unknown unless
a measured failure already establishes unhealthy. Distinct scopes and iperf
protocols are retained: a successful second test cannot erase a different scope's
failure/unavailability. Requested initial peer coverage requires the deployed DNN
rings; a single UE is not a successful peer probe and remains not_applicable.
An iperf pass means measurement completed, not acceptable performance. There are
no configured performance thresholds. Healthy summaries explicitly limit the
claim to executed checks and do not certify every path or VM resource capacity.

The loop allows 8 model rounds, 12 model tool invocations, 12 remote attempts,
2 invalid-answer corrections, 64 KiB per model message, 256 KiB serialized context
and 300 seconds overall (agent configurable up to 600). Invalid arguments and
unavailable tools return safe feedback without replaying raw provider exceptions.
All plugin calls share one collector budget; there are no per-plugin resets.
Fixed probe limits also bound requested traffic across the session. There is no
additional configurable traffic-volume scheduler in this iteration.

Timeouts preserve collected snapshots and never certify an in-flight active
probe. Caller cancellation propagates. Cancelling asyncio cannot stop an SSH
thread; the registry is retired and the operation may finish privately under its
watchdogs/timeouts. Calls are serialized, and temporary iperf processes have
owned process groups, a VM lock and cleanup/watchdogs. See the
[plugin reference](../worker/diagnosis/plugins/README.md) for precise probe limits.

## Operator CLI

The CLI uses actual SSH and, by default, actual Skynet. It loads the root `.env`
without overriding exported variables. Configure `SND_SSH_KEY`, `SKYNET_*` and
optionally `DIAGNOSIS_MODEL` (overrides `PLANNER_MODEL`). Supply the actual deployed
spec, IDs and VM addresses, never fixture IPs. Help/import performs no network I/O.

The operator CLI authorizes active probes by default, retaining its existing
baseline-check behaviour. `--no-active-probes` removes all checks/ping/iperf tools
and sends no probe traffic. `--plugins` accepts a trusted JSON list of metadata
(up to 16 records/64 KiB), replacing local defaults; it never loads Python code.
Checks-only mode does not contact the model or require model credentials.

```bash
python -m worker.diagnosis --request /private/request.json
python -m worker.diagnosis --request /private/request.json --checks-only --ue-peers
python -m worker.diagnosis --request /private/request.json --no-active-probes
python -m worker.diagnosis --request /private/request.json --plugins /private/plugins.json
python -m worker.diagnosis --request /private/request.json --checks-only --tests /private/tests.json
```

`--tests` is available only with `--checks-only`. Its JSON list has at most eight
explicit ping/iperf invocations and is validated before execution. Select real UE
identities from the deployed spec. For example, the invocation shape is
`{"tool":"iperf__run","arguments":{"dnn":DNN,"source_imsi":SOURCE_IMSI,"destination_imsi":DESTINATION_IMSI,"protocol":"udp","duration":3,"bitrate":1000000}}`,
where the uppercase placeholders must be replaced with actual JSON strings.
All invocations use the same registry, policy and budget as the model path.

Baseline deployment checks already inspect services, subscribers, gNB/UE
registration, PDU sessions, slices, NAT/forwarding and Internet/gateway ICMP.
The external baseline destination remains fixed at 8.8.8.8. Peer plugins do not
accept arbitrary external/cross-DNN destinations. Existing VMs need the updated
Ansible scripts/packages; the agent does not install dependencies or alter routes.

See the [current branch plan](diagnosis-plan.md). Automated tests control SSH and
HTTP I/O, exercising real production adapters; they do not establish acceptance
on a real UE network. That is the next live-validation stage.


The [live acceptance procedure](diagnosis-live-validation.md) provides the
operator-only runner, deployment/version gates, private reports and manual review
matrix. Preparing this runner does not establish live acceptance.


The [persistence repository](diagnosis-persistence.md) now stores owner-scoped
attempts, immutable final results and structured evidence. It is not yet wired
to API/jobs or the operator CLI and does not complete live acceptance.
