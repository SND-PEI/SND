# Backend API

Normally started by `docker compose up -d --build` (see the main README). To run it alone, from the project root:

```sh
pip install -r requirements.txt
export DATABASE_URL='postgresql+psycopg://USER:PASSWORD@HOST:5432/DATABASE'
alembic upgrade head
uvicorn app.main:app --app-dir backend --reload
```

Swagger: http://127.0.0.1:8000/docs. Database configuration is required when using persisted routes, not when importing the API or opening Swagger.

## Implemented

- `/auth/register`, `/auth/login`, `/auth/logout`: Argon2id passwords; random bearer tokens expire after 24 hours. Only token hashes are stored. Logout revokes the presented token.
- `/users/me`: retrieve/update email; delete an account only when it has no dependent history. An empty PATCH makes no change; explicit null is rejected. Email uniqueness ignores case.
- `/conversations`: create/list/read; each user message creates a planning job. The worker runs the Planner, stores the assistant reply and, for a proposal, the next validated version of the conversation's network spec.
- `/jobs/{job_id}` and `/steps`: persisted status and ordered execution steps of any job (planning, configuration generation, deployment, stop, diagnosis). `POST /jobs/{job_id}/retry` re-queues a failed planning job.
- `/network-specs`: read latest/exact revisions, history, diffs and approve an exact validated revision. Approval alone never deploys.
- Configuration generation: POST with `{"version": 1}` returns `202` and `job_id`. Poll `/jobs/{job_id}` for status and `generation_id`, then retrieve `/config-generations/{generation_id}` or its `/download` ZIP. Downloads use stored contents; they never regenerate the plan.
- `/deployments`: `POST` queues a deployment job for an approved version (409 if it is not approved or already has a pending/running deployment). The worker creates the VMs (one VM, or core/gNB/UE VMs), runs Ansible and `snd-check`, and stores each VM as a node. `GET /deployments/{id}` returns status, error lines and nodes; `/checks` returns the runtime checks. `POST /deployments/{id}/stop` queues a stop job that deletes every VM of a running or failed deployment.
- Diagnosis: `POST /deployments/{id}/diagnoses` starts an on-demand Diagnosis job; `GET /deployments/{id}/diagnoses`, `GET /diagnoses/{id}` and `POST /diagnoses/{id}/cancel`. See [diagnosis.md](diagnosis.md).
- `/saved-networks`: create/list/read/rename/delete. Preserve the exact revision, its conversation, originating request and latest successful configuration generation available when saved. Deleting a saved network only removes its bookmark and associations.

Still `501 Not Implemented`: correction proposals (`/fix-proposals/...`; Diagnosis is informative only and never applies fixes) and `POST /admin/knowledge/documents` (the RAG index is built from `worker/rag/knowledge/` by the worker).

Planning, deployment, stop and diagnosis jobs are stored as `pending` and executed by one shared worker (`python -m worker.jobs`, the `worker` service in docker compose). On start, the worker fails jobs that a previous worker left running. Configuration generation still runs as an in-process FastAPI background task.

Send `Authorization: Bearer <access_token>` on protected routes. Each query is restricted to the authenticated owner. Invalid credentials return 401; absent resources or another user's resources return 404; data conflicts, unvalidated revisions and unavailable artifacts return 409. Invalid request fields return 422. Database failures do not expose SQL or secrets.

Diffs compare top-level fields to the previous stored revision. `changes` is an array of `{"field": "revision", "before": 1, "after": 2}`; the first revision is compared with an empty object. Arrays and nested objects appear as complete field values.

Account deletion retains existing history by refusing conflicting deletions (409). Saved-network deletion preserves plans, configuration files and deployments. Specification status values used here are `draft`, `validated`, `approved`; approval rechecks the shared NetworkSpec schema.

## Tests

Normal tests:

```sh
pytest -q
```

PostgreSQL tests require a **disposable, migrated database**. The endpoint fixture only resets databases named `test_*` or `*_test`, requires explicit reset opt-in and checks the connected database name before truncating user data. Never use a shared database.

```sh
export SND_ALLOW_TEST_DATABASE_RESET=1
export TEST_DATABASE_URL='postgresql+psycopg://USER:PASSWORD@HOST:5432/snd_test'
DATABASE_URL="$TEST_DATABASE_URL" alembic upgrade head
pytest -q
```

These tests cover API round trips, authentication/revocation, ownership, rollback, revision immutability, exact-version approval, generation failures and stored ZIP downloads. Unit and OpenAPI tests run without PostgreSQL.

## NetworkSpec v3 compatibility

The API uses the exact shared v3 model from the Planner branch. OpenAPI,
JSON Schema and examples use `schema_version: "3.0"`, `memory_mib` and
`disk_mib` (integer MiB). Frontend integrations must consume and submit this
contract; renaming v2 resource fields alone does not convert their units.
The model also enforces 1 to 11 gNBs (several only on one VM), safe identifiers, at most 512 UEs per group and 1024 in total, subnet
capacity and exclusion of reserved VM networks. The deployment accepts one VM
or three VMs (core / gNB / UEs).

Stored JSONB is not automatically converted. Before upgrading an existing
environment, inspect `network_spec_versions.spec_data` for v2 payloads and
retain a backup. Regenerate disposable development proposals with the v3
Planner. If history must be preserved, prepare an explicit conversion with
agreed unit semantics and validate every result against the complete v3
model before updating data; do not silently relabel or delete old revisions.
No database table change is required solely for the v3 JSON format.
Legacy stored specs return HTTP 409 on validated reads, approval and
configuration generation, without changing their data.
