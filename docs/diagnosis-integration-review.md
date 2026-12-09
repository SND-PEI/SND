# PR #96 integration review — 9 December 2026

## Scope and dependencies

Reviewed the current GitHub PR heads and Mario's comment:
https://github.com/SND-PEI/SND/pull/96#issuecomment-7546814017

| PR | Reviewed head | Treatment in #96 |
| --- | --- | --- |
| #90 | c0d8629 | Contract dependency, already merged into dev upstream. |
| #91 | 30c61f7 | Inherited log sources/history, safe bounded observations and normalization. |
| #92 | 9b0cb60 | Inherited English prompt, bounded correction feedback and final-answer budget opportunity. The integration deliberately invokes the model after healthy checks to allow additional authorized measurements and interpretation. |
| #93 | b7a7df7 | Inherited owner-filtered repositories/metadata/migration, Planner compatibility and checks/logs observation policy. |
| #94 | a2aaaa1 | Inherited single normal-check connectivity source, ping removal, measured loss/RTT, sample coverage and compact report counts. |
| #95 | 42ff345 | Inherited corrected TCP/UDP executor, query/report contracts, same-DNN authorization, configurable safety limits and owned-process cleanup. |

Dependencies were incorporated into this branch through local merge commits; no
previous PR branch was modified. These local history integrations are not a merge
of any pull request into dev. No force-push or automatic PR merge is used.
The original working tree remains on its UI branch with its existing local changes;
all #96 work is in `/tmp/snd-pr96`.

The checker, deployment SSH adapters, `IperfQuery` and operational limits remain
byte-for-byte identical to #95. Owner metadata, repository implementation and backend
migration remain identical to #93. Their appearance in the stacked PR diff is
inherited work, not new integration functionality.

## Mario's review and integration fixes

1. **Keep the registry architecture.** Per the requested decision, retain dynamic
   discovery, deployment-bound sessions and optional iPerf, despite the suggestion
   that a fixed tool list could suffice. Remove stale ping metadata/imports/CLI
   dispatch and initial `ping__run` dependency. Existing checks collect connectivity
   once, including sampled peer coverage.
2. **Rejected calls must not change measured health.** Add a small generic registry
   execution boundary: strict validation and optional local `PluginTool.preflight`
   precede `on_started`. The iPerf adapter performs deployment authorization and
   budget checks in preflight. Only admitted active probes become pending. Exceptions
   after admission, cancellation and inconclusive results retain uncertainty. Pending
   scopes include canonical validated arguments/defaults, so another target, protocol,
   direction or load cannot clear a different attempt. Rejected retries also leave
   older pending attempts intact. Matching completed pass/fail evidence resolves the
   scope. Cancellation still retires the registry.
3. **Model failure must preserve observed health.** Every inconclusive exit reads
   `session.health` directly and keeps outcome inconclusive. The result validator now
   permits healthy/inconclusive, while still rejecting healthy/diagnosed, unsupported
   references, causes on inconclusive results and healthy outcomes without healthy
   observations.

Valid model summaries now pass through normal validation and scrubbing instead of
being replaced with generic healthy prose. The model cannot set health or supply
identity/evidence. iPerf observations keep their complete query context even without
a valid report. Health uses compact-check normalization and distinct measurement
scopes; no arbitrary throughput/RTT/jitter/loss thresholds are introduced.

## Integration-owned files

- `worker/diagnosis/session.py`: discovery, default Diagnosis ownership, initial checks and pending admission/scopes.
- `worker/diagnosis/agent.py`: current prompt/tools, observed health on all inconclusive exits, validated summaries, inherited budget behavior adapted to the registry.
- `worker/diagnosis/health.py`: existing peer coverage, compact observation states and independent iPerf scopes.
- `worker/diagnosis/__main__.py`: current registry tools and explicit TCP/UDP CLI requests; remove retired options.
- `worker/diagnosis/evidence.py`: retain canonical query attribution on iPerf evidence, including unavailable results.
- `worker/diagnosis/plugins/registry.py`: preserve #93 ownership filtering while adding iPerf and execution notifications.
- `worker/diagnosis/plugins/iperf.py`: side-effect-free preflight using #95 authorization and collector budget.
- `worker/plugins/contracts.py`, `worker/plugins/registry.py`: optional backwards-compatible preflight/admission boundary; existing Planner calls remain valid.
- `shared/models/diagnosis.py`: narrowly allow healthy/inconclusive.
- `tests/diagnosis/test_session_regressions.py`: 25 regression cases for rejection, interruption, scope, retries, model failure, validation and session isolation.
- `tests/diagnosis/test_registry_agent_integration.py`: discovery/Skynet/SSH round trips, current policy, explicit TCP/UDP CLI, missing tools and measured scope.
- `tests/diagnosis/test_agent.py`, `test_cli.py`, `test_iperf_plugin.py`: adapt existing fixtures/contracts to retired duplicate probes, owner filtering and preserved budget feedback.
- `tests/check/test_snd_report_size.py`: update only expected discovered tool names; retain single-check invocation and bounded report assertions.
- `docs/diagnosis.md`, `docs/diagnosis-plan.md`, `docs/diagnosis-review.md`, `worker/diagnosis/plugins/README.md` and this report: current scope, policies, CLI and evidence semantics.

Other changed files originate from the dependency merges described above.

## Validation and limits

- Complete Python suite: **1032 passed, 18 skipped**, one existing Starlette/httpx
  deprecation warning; final run completed in 10.78 seconds.
- Relevant Diagnosis/registry/contracts suite passed before the final additional
  regressions; the complete run includes all 25 new regression cases and TCP/UDP CLI cases.
- CLI help executed successfully and `git diff --check` passed.
- Tests use actual production registry, Skynet client and SSH adapters with controlled
  HTTP/SSH I/O. No real VMs, UEs, traffic generation or live model acceptance was run.
- The 18 PostgreSQL skips require a configured disposable `TEST_DATABASE_URL`.
- System pytest lacks dependencies; the existing `/tmp/snd-pr94-venv` supplies them.
  Sandboxed asyncio teardown hung; successful runs used that interpreter outside
  the sandbox. This did not require a project runtime change.
- Prior #94/#95 live clone/template acceptance remains a dependency before merge,
  as documented in those PRs. Existing templates must contain iPerf3 via the normal
  preparation workflow; no template, shared infrastructure or deployment was changed.
- Prompt/schema/reference checks cannot prove semantic truth or causal accuracy of
  arbitrary model prose. Live interpretation acceptance is still required. No RAG,
  remediation, new workflow, persistence or UI was added.
