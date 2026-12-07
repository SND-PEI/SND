# Diagnosis persistence

## Scope

`SQLAlchemyDiagnosisRepository` stores informative Diagnosis attempts and their
structured observations. It runs no SSH/model tools, schedules no jobs, changes
no deployment/job state and creates no fix proposals. API routes remain at their
previous behaviour; workflow/API wiring belongs to the next branch.

The repository trusts a backend/worker caller, not an LLM-supplied identity.
Creation verifies ownership of the job, deployment and network spec, matches the
exact deployment revision, and compares the validated stored NetworkSpec content
with the request. Reads and mutations filter through all three owners. A missing
or foreign-owned record is not disclosed. VM target authorization/construction
remains the workflow caller's responsibility; saving a request never authorizes
an SSH connection.

## Stored data and lifecycle

The existing `diagnoses` table gains `schema_version=1.0` context: deployment,
job/spec/revision references, purpose, peer selection, execution status, timestamps,
health/outcome, summary/cause/references and a scrubbed snapshot of the previous
deployment observation. The spec is referenced through its exact stored revision,
not duplicated with raw configuration or credentials. Oversized previous
observations become explicit bounded-output error snapshots.

Execution status is distinct from observed health:

| State | Meaning / permitted next state |
| --- | --- |
| pending | Stored attempt; may start, fail or be cancelled. |
| running | Worker claimed execution; may record evidence, complete, fail or cancel. |
| succeeded | A validated result was produced; its network health can be healthy, unhealthy or unknown. |
| failed | Attempt did not produce a final result; code execution_failed or timeout, with partial evidence retained. |
| cancelled | Attempt cancelled, including before start; partial evidence retained. |

The repository never changes `Job.status`. One structured attempt per job is
protected by a partial unique index. Repeating an identical create, start,
completion or terminal failure/cancellation is idempotent where applicable.
Conflicting replays, changed identities and transitions out of terminal states
are rejected. An idempotent completion compares the entire scrubbed result.
Use a new job for a new diagnosis attempt.

Evidence is stored in the existing `diagnosis_evidence` table with a stable
per-attempt evidence key, position and JSONB payload. This preserves tool/role,
source, scrubbed output, per-pair results, measurements/units and coverage.
The UUID database row key is separate from the model-visible e1/e2 references.
New structured evidence has no raw `command` or text `output` column content.
IDs and positions are unique per attempt. Cause references must exist; unavailable
or not-applicable evidence and tool error objects cannot support a cause.

`record_evidence` accepts a complete ordered snapshot. Its stored prefix cannot
be edited, reordered or removed; only a suffix can be appended. This supports
safe progress retries and preserves evidence when an attempt later fails.
There are at most 13 records (initial observation plus twelve remote attempts),
16 KiB per raw output, 64 KiB per complete evidence item, 4,000 characters for
summary/cause and 256 KiB for a final result. Oversized or invalid evidence is
rejected, not silently truncated into a different measurement. Redaction uses
the same pure shared helper as runtime collection and remains best-effort.

## Transactions and querying

The caller owns commit/rollback. Methods flush only; returned records are
Pydantic snapshots and cannot mutate stored evidence. Keep database transactions
short and commit status changes before calling network/model tools.

Creation locks the owned job. Mutations lock the owned diagnosis using FOR UPDATE
NOWAIT. Concurrent writes cannot mix evidence snapshots or overwrite a terminal
result. Lock contention is a database error requiring rollback and a caller-level
retry/conflict response; it does not imply a failed network. Scheduler/recovery
policy belongs to the workflow stage.

- create(user_id, request): validate immutable context and create/replay pending.
- start(user_id, diagnosis_id): mark running or return the existing running state.
- record_evidence(user_id, diagnosis_id, evidence): append/replay a running snapshot.
- complete(user_id, diagnosis_id, result): validate identity, persist evidence and final result atomically.
- fail(..., code, evidence=...) / cancel(..., evidence=...): retain partial evidence and close the attempt.
- get(user_id, diagnosis_id): owned record or None.
- list_for_deployment(user_id, deployment_id, limit=20, offset=0): owned results,
  newest first with deterministic ID ordering; limit 1–100, offset 0–10,000.

Health is computed by the runtime agent, not invented by the persistence layer.
Stored results are revalidated contracts from the trusted worker; storage does
not independently repeat probes or prove the causal explanation.

## Migration and legacy history

Apply Alembic revision c1a8b7d29031 after 8d02f41a7c10. It is additive and does not
infer health, owners, deployment IDs or revisions for old diagnoses. Old rows keep
schema_version=NULL and remain untouched, including old evidence and fix proposal
associations. Structured repository queries exclude them rather than fabricate
new diagnoses from incomplete history. Existing legacy writers remain compatible.

Database constraints enforce complete structured context, lifecycle/result
coherence, unique job/evidence identities and the deployment's exact spec/revision
foreign key. A supporting unique key is added to deployments. Downgrade refuses
to drop the new columns while structured diagnoses or payloads remain; explicit
archival/removal must precede downgrade. It does not silently erase new history.

## Verification

The PostgreSQL tests require a migrated disposable TEST_DATABASE_URL. All normal
repository tests roll back their data; the concurrency test commits only its own
unique records and removes them afterwards. The existing API tests reset data
and require SND_ALLOW_TEST_DATABASE_RESET=1 and a database named test_* or *_test.
Never point that setting to an application database.

`test_diagnosis_migration_postgresql.py` additionally requires a DIFFERENT disposable
TEST_DIAGNOSIS_MIGRATION_URL and explicit reset opt-in. It resets that test database,
seeds legacy diagnosis/evidence/fix rows at the old revision, upgrades, verifies
preservation, tests downgrade refusal with structured data, and checks a safe
legacy-only downgrade/upgrade round trip. Run migration tests sequentially per
database; do not share their database with other test runs.

```bash
# Both URLs must refer to separate disposable databases already prepared for tests.
export TEST_DATABASE_URL='postgresql+psycopg://USER@127.0.0.1:PORT/test_diagnosis'
export TEST_DIAGNOSIS_MIGRATION_URL='postgresql+psycopg://USER@127.0.0.1:PORT/test_diagnosis_migration'
export SND_ALLOW_TEST_DATABASE_RESET=1
DATABASE_URL="$TEST_DATABASE_URL" python -m alembic upgrade head
python -m pytest -q
DATABASE_URL="$TEST_DATABASE_URL" python -m alembic check
```

This branch was validated against an isolated local PostgreSQL container. It does
not complete live VM/Skynet acceptance. By the user's request to advance, stage 9
was developed while stage 8 remains pending. Authenticated orchestration and UI
are still later steps; the laboratory gap must remain explicit during integration.
