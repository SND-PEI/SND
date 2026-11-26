# FastAPI contract implementation

## Sources and scope

Reviewed the official [use cases](https://mariosantoslp.github.io/SND-microsite/docs/milestones/semester1/ms2-elaboration/use-cases), [requirements](https://mariosantoslp.github.io/SND-microsite/docs/milestones/semester1/ms2-elaboration/requirements), [domain model and diagram](https://mariosantoslp.github.io/SND-microsite/docs/milestones/semester1/ms2-elaboration/domain-model), and [architecture](https://mariosantoslp.github.io/SND-microsite/docs/milestones/semester1/ms2-elaboration/architecture) on 2026-11-15. Browser retrieval failed; direct HTTPS retrieval succeeded for all four pages and the domain diagram.

The API declares 35 operations plus the unchanged health endpoint. Every new operation calls the existing `not_implemented()` helper. Success responses document intended future behavior; valid requests currently receive 501. No services, repositories, database access, Worker calls, authentication dependencies or business logic were added. No URL version prefix was added.

## Files

Added API routers, schemas, the shared `api/utils.py` placeholder helper, `main.py` and this report. Routers cover authentication, users, conversations, NetworkSpecs, configurations, deployments, jobs, saved networks, fix proposals and knowledge administration. No admin-specific schema is defined because document input is unresolved. The shared `NetworkSpec` model is imported from `shared/models/network_spec.py`, taken unchanged from PR #1 at commit `c8566f3c73292f2794aa151a1ec62825b55fe751`. This branch integrates the PR #1 history, including its shared example, generated JSON Schema and contract tests. The Planner integration updates the shared contract to version 3.0, with integer memory_mib/disk_mib fields replacing decimal memory_mb/disk_gb. Existing v2 payloads require explicit unit conversion; stored JSONB is not automatically migrated. The shared contract includes with plmn, tac, core, dnns and ue_groups; network_functions and ues are no longer accepted. PR #1 still needs its pending review resolved before integration into dev.

## Endpoints and requirements

### auth.py

| Method | Path | Intended success | Basis |
|---|---|---|---|
| POST | `/auth/register` | 201 | UC01; FR01 |
| POST | `/auth/login` | 200 | UC02; FR02 |
| POST | `/auth/logout` | 204 | UC03; FR03 |

### users.py

| Method | Path | Intended success | Basis |
|---|---|---|---|
| GET | `/users/me` | 200 | Newly confirmed user management contract |
| PATCH | `/users/me` | 200 | Email-only partial update |
| DELETE | `/users/me` | 204 | Account deletion; policies deferred |

### conversations.py

| Method | Path | Intended success | Basis / semantics |
|---|---|---|---|
| POST | `/conversations` | 201 | UC04-UC05, UC07; FR04, FR06, FR12-FR17. No creation body is specified. |
| GET | `/conversations/{conversation_id}` | 200 | UC04-UC05, UC07; FR04, FR06, FR12-FR17. |
| POST | `/conversations/{conversation_id}/messages` | 202 | UC04-UC05, UC07; FR04, FR06, FR12-FR17. Accepts requests, clarification replies and refinement instructions; processing is asynchronous. |
| GET | `/conversations/{conversation_id}/messages` | 200 | UC04-UC05, UC07; FR04, FR06, FR12-FR17. |
| GET | `/conversations` | 200 | Review feedback: populate the conversation sidebar. |

### network_specs.py

| Method | Path | Intended success | Basis / semantics |
|---|---|---|---|
| GET | `/network-specs/{spec_id}` | 200 | UC04-UC07; FR05-FR18. |
| GET | `/network-specs/{spec_id}/versions/{version}` | 200 | UC06-UC07; FR16, FR18. |
| GET | `/network-specs/{spec_id}/versions/{version}/diff` | 200 | UC07; FR16. Diff format remains to be specified. |
| POST | `/network-specs/{spec_id}/versions/{version}/approve` | 200 | UC06, UC09; FR18. Records approval; does not start deployment or bypass validation. |
| GET | `/network-specs/{spec_id}/versions` | 200 | Review feedback: list available revisions. |

### configurations.py

| Method | Path | Intended success | Basis / semantics |
|---|---|---|---|
| POST | `/network-specs/{spec_id}/config-generations` | 202 | UC08; FR19-FR21. Requires a validated specification and a JSON body containing `version`, corresponding to `NetworkSpec.revision`. |
| GET | `/config-generations/{generation_id}` | 200 | UC08; FR19-FR21. |
| GET | `/config-generations/{generation_id}/download` | 200 | UC08; FR20-FR21. Binary response; packaging and exact media type remain unspecified. No files are generated or read by this stub. |

### deployments.py

| Method | Path | Intended success | Basis / semantics |
|---|---|---|---|
| POST | `/deployments` | 202 | UC09, UC14; FR10, FR18, FR22-FR27, FR31, FR35. Requires validation and exact-version approval. Acceptance does not mean deployment is complete. |
| GET | `/deployments/{deployment_id}` | 200 | UC10; FR27, FR35. |
| GET | `/deployments/{deployment_id}/checks` | 200 | UC09-UC10; FR24-FR25, FR27. |
| POST | `/deployments/{deployment_id}/stop` | 202 | UC11; FR28, FR35. Stops the network, deletes its VMs and releases resources; a new deployment is needed to run it again. Acceptance does not mean cleanup is complete. |
| GET | `/deployments` | 200 | Review feedback: list the user's deployments. |

### jobs.py

| Method | Path | Intended success | Basis / semantics |
|---|---|---|---|
| GET | `/jobs/{job_id}` | 200 | NFR06, NFR08, NFR11, NFR12; FR35. Initial job status enum is pending Worker review. |
| GET | `/jobs/{job_id}/steps` | 200 | NFR06, NFR08, NFR11, NFR12; FR35. |

### saved_networks.py

| Method | Path | Intended success | Basis / semantics |
|---|---|---|---|
| POST | `/saved-networks` | 201 | UC12; FR29, FR32. Preserve the request, exact specification and associated configurations. |
| GET | `/saved-networks` | 200 | UC13; FR30, FR32. Ownership enforcement is deferred. |
| GET | `/saved-networks/{network_id}` | 200 | UC13-UC14; FR30-FR32. Refinement uses conversations; redeployment uses deployments. |
| PATCH | `/saved-networks/{network_id}` | 200 | Newly confirmed metadata editing; name only |
| DELETE | `/saved-networks/{network_id}` | 204 | Newly confirmed deletion; deployment/history effects deferred |

### diagnoses.py

| Method | Path | Intended success | Basis / semantics |
|---|---|---|---|
| GET | `/fix-proposals/{proposal_id}` | 200 | FR24-FR25. Internal diagnostic tools are not exposed. |
| POST | `/fix-proposals/{proposal_id}/approve` | 202 | FR25. The Executor applies the approved correction; acceptance does not mean the repair is complete. |
| POST | `/fix-proposals/{proposal_id}/reject` | 200 | Review feedback: record rejection without execution; returns FixProposalResponse. |

### admin.py

| Method | Path | Intended success | Basis / semantics |
|---|---|---|---|
| POST | `/admin/knowledge/documents` | 202 | UC15; FR33-FR34. Contract incomplete: document input, upload/replacement semantics and supported Open5GS version selection require specification. No mandatory upload mechanism is defined. Future processing must enforce administrator access and update the RAG index automatically. |

### main.py

`GET /health` → 200, `{"status": "ok"}`; unchanged existing operational check.

## Schemas

Authentication schemas: `RegisterRequest`, `LoginRequest`, `UserResponse`, `TokenResponse` from `schemas/auth.py`.

Created:
- `schemas/users.py`: `UpdateUserRequest` (optional email).
- `schemas/jobs.py`: `JobAcceptedResponse`, `JobResponse`, `JobStepResponse`.
- `schemas/conversations.py`: `CreateMessageRequest`, `ConversationResponse`, `MessageResponse`, `MessageAcceptedResponse`.
- `schemas/network_specs.py`: `NetworkSpecResponse`, `NetworkSpecVersionResponse`, `NetworkSpecDiffResponse`, `ApprovalResponse`.
- `schemas/configurations.py`: `CreateConfigGenerationRequest`, `GeneratedConfigResponse`, `ConfigGenerationResponse`.
- `schemas/deployments.py`: `CreateDeploymentRequest`, `NodeResponse`, `DeploymentResponse`, `DeploymentCheckResponse`.
- `schemas/saved_networks.py`: `SaveNetworkRequest`, `SavedNetworkResponse`, `UpdateSavedNetworkRequest`.
- `schemas/diagnoses.py`: `FixProposalResponse`.

`JobAcceptedResponse` is reused for asynchronous operations; `MessageAcceptedResponse` inherits it. `GeneratedConfigResponse` is shared by generation and saved-network responses. Simple collections use arrays without invented pagination. Domain timestamps retain the diagram's camelCase field names. IDs use strings, consistent with existing `UserResponse`; versions use integers without undocumented bounds. Job, step and deployment statuses use shared string enums proposed for Worker review. Fix-proposal status also uses its proposed shared enum; NetworkSpec status remains a string pending agreement. Diff/fix changes remain opaque JSON. `NetworkSpecResponse.spec` is the shared `NetworkSpec`, with its exact version in `spec.revision`; the duplicate response `version` and untyped `components` fields are removed. API request/path `version` selects that revision.

Messages now include `id`, optional `spec_id` and `spec_version` for the exact plan produced by a reply. Conversations expose the current plan reference with the same optional fields. Async message acceptance still returns a job ID, since no spec exists yet at acceptance.

Generic jobs no longer require planning-only `intent` or `missing_fields`. Job steps retain an optional error summary and add `error_lines: list[str]`; deployment responses also expose error lines for failure feedback. Runtime checks use `{name, passed, detail, target}` to match the deployment contract; `target` is what a check is about: an NF, the gNB, an IMSI or `imsi/dnn` (null when it applies to the whole network). Generated configuration responses include `content` for file previews, and generation results identify the source `spec_id` and `version`.

## Unresolved decisions before service integration

- **Knowledge base:** document content input, upload versus text versus replacement, update identity, and Open5GS version selection are unspecified. The route intentionally has no request body contract yet and cannot perform an update. Its declared 202/job response describes the future indexing operation, not an established upload protocol. Administrator enforcement is deferred.
- **Configuration editing (FR20):** specify whether editing occurs in SND or externally after download. No editing endpoint was invented.
- **Configuration generation:** version selection is explicit in the request body. Storage, generation/job identity and generated-file version encoding still need agreement.
- **Downloads:** archive layout and media type are unspecified. `application/octet-stream` is a generic binary placeholder; ZIP is not required. No file handling is implemented.
- **Shared NetworkSpec:** the PR #1 model is reused unchanged; its documented limits still apply. Agree on status vocabulary separately from the plan schema.
- **Diffs and fixes:** define machine-readable change representations. The API currently treats changes as JSON. Fix approval declares 202 with a job ID, following asynchronous Executor application; it does not imply completed repair. Rejection is now exposed as a synchronous decision returning the proposal; no rejection execution logic is implemented.
- **Statuses and job results:** review the initial job, step and deployment enums against the forthcoming `deploy()` implementation with Mário. Review the initial FixProposalStatus values with Francisco. Generic jobs omit planning-only fields; a typed planning result and result associations still need agreement.
- **Deployment resources:** specify reservation units, full allocated-resource representation, and UE registration/connectivity representation. Current responses include the documented nodes plus user/spec associations from FR35; the contract remains incomplete for detailed resource reporting.
- **Saved networks:** define how original request and configuration associations are resolved from the exact spec version, including networks saved before configs exist. The create request uses name and exact spec reference; responses expose request/configuration data required by FR29. Reopening/refinement conversation association remains to be specified.
- **General field conventions:** confirm ID/version formats, nullable fields, and schema payload types with the future shared model. Diagram attributes identify concepts but do not define wire types. Conversation title assignment is unspecified, so creating one requires no body. Authentication/logout mechanism and all authorization remain deferred.

## Verification

Start the application from the repository root with `backend/.venv/bin/python -m uvicorn app.main:app --app-dir backend --reload` and open `http://127.0.0.1:8000/docs`. Swagger loads the 36 operations (35 stubs and health) from `/openapi.json`. Valid requests to stubs return 501; `/health` returns 200. Success codes in Swagger describe future behavior.

Automated contract tests are included in `backend/tests/test_api_contract.py`.
From the repository root, install `requirements.txt` and run
`python -m pytest -q` with the virtual environment activated. The test client
runs the application without external infrastructure. Coverage includes the
exact operation inventory, documented schemas/status codes/path parameters,
all placeholder responses, required and invalid request inputs, partial updates,
health and Swagger, shared NetworkSpec integration, and the frontend/Worker
response fields. These tests do not implement or validate business logic.

Further decisions include explicit-null semantics in partial updates and deletion
retention/cascading policies. Saved-network editing changes only its name;
specification changes use the conversation refinement workflow.

## Initial status enums for review

`shared/models/statuses.py` defines the allowed values shared by the API and
future Worker. The values below are an initial proposal, not extracted from
`deploy()`: that implementation was not present in the published branches when
these enums were added. Mário should review deployment and step values against
its output before integration.

| Enum | Values | Meaning |
|---|---|---|
| `FixProposalStatus` | `pending`, `approved`, `rejected` | User decision on the correction; pending review with Francisco. |
| `JobStatus` | `pending`, `running`, `succeeded`, `failed` | State of the asynchronous operation. |
| `JobStepStatus` | `pending`, `running`, `succeeded`, `failed` | State of an individual execution step. |
| `DeploymentStatus` | `pending`, `deploying`, `running`, `failed`, `stopping`, `stopped` | State of the network and its infrastructure. |

A deployment job can be `succeeded` while the network is `running`. For stop,
`stopping` means cleanup is in progress; `stopped` means shutdown, VM deletion
and resource release have completed. Failed cleanup must not be reported as
`stopped`. These are contract meanings only; no transitions, persistence or
Worker execution are implemented. All endpoint stubs still return 501.

Job and step enums are separate even though their initial values match, so
future changes can be reviewed independently. `FixProposalResponse.status`
uses the initial FixProposalStatus enum, pending review with Francisco. Node state and
NetworkSpec status are outside this enum change.

For fix proposals, `pending` means awaiting a user decision, `approved` means the user authorized the correction, and `rejected` means the user declined it. Approval does not imply successful execution; execution is tracked through the associated job and deployment. No transition or approval logic is implemented.
