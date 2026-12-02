# Backend API

Run from the project root:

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
- `/conversations`: create/list/read; persist messages and their planning jobs. Planning jobs remain pending until Planner execution is integrated separately; no AI reply is simulated.
- `/network-specs`: read latest/exact revisions, history, diffs and approve an exact validated revision. Approval never deploys a VM. The Planner can insert validated immutable revisions through `app.repositories.network_specs.add_version`; it must retain the producing job reference.
- `/saved-networks`: create/list/read/rename/delete. Preserve the exact revision, originating request and latest successful configuration generation available when saved. Saving requires a producing job linked to the original message. Deleting a saved network only removes its bookmark and associations.
- Configuration generation: POST with `{"version": 1}` returns `202` and `job_id`. Poll `/jobs/{job_id}` for status and `generation_id`, then retrieve `/config-generations/{generation_id}` or its `/download` ZIP. Files and README come from the existing renderer. Downloads use stored contents; they never regenerate the plan.
- `/jobs/{job_id}` and `/steps`: retrieve persisted status and ordered execution steps.

Send `Authorization: Bearer <access_token>` on protected routes. Each query is restricted to the authenticated owner. Invalid credentials return 401; absent resources or another user's resources return 404; data conflicts, unvalidated revisions and unavailable artifacts return 409. Invalid request fields return 422. Database failures do not expose SQL or secrets.

Diffs compare top-level fields to the previous stored revision. `changes` is an array of `{"field": "revision", "before": 1, "after": 2}`; the first revision is compared with an empty object. Arrays and nested objects appear as complete field values.

Configuration generation uses FastAPI background tasks and separate database transactions. Job status, files and failures are persisted. This is in-process execution, without a durable queue or automatic recovery after API process termination. Planning execution and deployment execution remain separate integrations. Deployments, diagnoses and knowledge administration still return 501.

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

## Planner integration handoff

The message endpoint already stores the user message and its planning job. PR #86's `PlannerConversation.run()` currently calls `append_turn()` for both request and response: do not call it unchanged from this endpoint, or the request will be duplicated.

The future job handler must load history before the triggering message, pass that message once to the Planner, store only the new assistant reply, and insert each generated plan using `add_version(..., produced_by_job_id=job.id)`. Keep the reply's `spec_id`/`spec_version` association and commit the result with the job status. Actual Planner execution remains separate from this PR.

Requirements retain the API, database, renderer, deployment and Argon2 dependencies and explicitly include PR #86's `python-dotenv` addition.

## NetworkSpec v3 compatibility (PR #86)

The API uses the exact shared v3 model from the Planner branch. OpenAPI,
JSON Schema and examples use `schema_version: "3.0"`, `memory_mib` and
`disk_mib` (integer MiB). Frontend integrations must consume and submit this
contract; renaming v2 resource fields alone does not convert their units.
The model also enforces one gNB, safe identifiers, at most 1024 UEs, subnet
capacity and exclusion of reserved VM networks.

Stored JSONB is not automatically converted. Before upgrading an existing
environment, inspect `network_spec_versions.spec_data` for v2 payloads and
retain a backup. Regenerate disposable development proposals with the v3
Planner. If history must be preserved, prepare an explicit conversion with
agreed unit semantics and validate every result against the complete v3
model before updating data; do not silently relabel or delete old revisions.
No database table change is required solely for the v3 JSON format.
Legacy stored specs return HTTP 409 on validated reads, approval and
configuration generation, without changing their data.

For integration, preserve the v3 shared files, examples and contract tests
when merging #85 and #86, retain dependencies from both branches, and run
the combined test suite. Planner execution remains a separate task.
