# FastAPI contract implementation

## Sources and scope

Reviewed the official [use cases](https://mariosantoslp.github.io/SND-microsite/docs/milestones/semester1/ms2-elaboration/use-cases), [requirements](https://mariosantoslp.github.io/SND-microsite/docs/milestones/semester1/ms2-elaboration/requirements), [domain model and diagram](https://mariosantoslp.github.io/SND-microsite/docs/milestones/semester1/ms2-elaboration/domain-model), and [architecture](https://mariosantoslp.github.io/SND-microsite/docs/milestones/semester1/ms2-elaboration/architecture) on 2026-11-15. Browser retrieval failed; direct HTTPS retrieval succeeded for all four pages and the domain diagram.

The API declares 31 operations plus the unchanged health endpoint. Every new operation calls the existing `not_implemented()` helper. Success responses document intended future behavior; valid requests currently receive 501. No services, repositories, database access, Worker calls, authentication dependencies or business logic were added. No URL version prefix was added.

## Files

Added API routers, schemas, the shared `api/utils.py` placeholder helper, `main.py` and this report. Routers cover authentication, users, conversations, NetworkSpecs, configurations, deployments, jobs, saved networks, fix proposals and knowledge administration. No admin-specific schema is defined because document input is unresolved. No shared domain schema existed in `shared/schemas/`.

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
| POST | `/conversations/` | 201 | UC04-UC05, UC07; FR04, FR06, FR12-FR17. No creation body is specified. |
| GET | `/conversations/{conversation_id}` | 200 | UC04-UC05, UC07; FR04, FR06, FR12-FR17. |
| POST | `/conversations/{conversation_id}/messages` | 202 | UC04-UC05, UC07; FR04, FR06, FR12-FR17. Accepts requests, clarification replies and refinement instructions; processing is asynchronous. |
| GET | `/conversations/{conversation_id}/messages` | 200 | UC04-UC05, UC07; FR04, FR06, FR12-FR17. |

### network_specs.py

| Method | Path | Intended success | Basis / semantics |
|---|---|---|---|
| GET | `/network-specs/{spec_id}` | 200 | UC04-UC07; FR05-FR18. |
| GET | `/network-specs/{spec_id}/versions/{version}` | 200 | UC06-UC07; FR16, FR18. |
| GET | `/network-specs/{spec_id}/versions/{version}/diff` | 200 | UC07; FR16. Diff format remains to be specified. |
| POST | `/network-specs/{spec_id}/versions/{version}/approve` | 200 | UC06, UC09; FR18. Records approval; does not start deployment or bypass validation. |

### configurations.py

| Method | Path | Intended success | Basis / semantics |
|---|---|---|---|
| POST | `/network-specs/{spec_id}/config-generations` | 202 | UC08; FR19-FR21. Requires a validated specification; version selection remains to be specified. |
| GET | `/config-generations/{generation_id}` | 200 | UC08; FR19-FR21. |
| GET | `/config-generations/{generation_id}/download` | 200 | UC08; FR20-FR21. Binary response; packaging and exact media type remain unspecified. No files are generated or read by this stub. |

### deployments.py

| Method | Path | Intended success | Basis / semantics |
|---|---|---|---|
| POST | `/deployments/` | 202 | UC09, UC14; FR10, FR18, FR22-FR27, FR31, FR35. Requires validation and exact-version approval. Acceptance does not mean deployment is complete. |
| GET | `/deployments/{deployment_id}` | 200 | UC10; FR27, FR35. |
| GET | `/deployments/{deployment_id}/checks` | 200 | UC09-UC10; FR24-FR25, FR27. |
| POST | `/deployments/{deployment_id}/stop` | 202 | UC11; FR28, FR35. Acceptance does not mean resources have been released. |

### jobs.py

| Method | Path | Intended success | Basis / semantics |
|---|---|---|---|
| GET | `/jobs/{job_id}` | 200 | NFR06, NFR08, NFR11, NFR12; FR35. Status vocabulary remains unspecified. |
| GET | `/jobs/{job_id}/steps` | 200 | NFR06, NFR08, NFR11, NFR12; FR35. |

### saved_networks.py

| Method | Path | Intended success | Basis / semantics |
|---|---|---|---|
| POST | `/saved-networks/` | 201 | UC12; FR29, FR32. Preserve the request, exact specification and associated configurations. |
| GET | `/saved-networks/` | 200 | UC13; FR30, FR32. Ownership enforcement is deferred. |
| GET | `/saved-networks/{network_id}` | 200 | UC13-UC14; FR30-FR32. Refinement uses conversations; redeployment uses deployments. |

| PATCH | `/saved-networks/{network_id}` | 200 | Newly confirmed metadata editing; name only |
| DELETE | `/saved-networks/{network_id}` | 204 | Newly confirmed deletion; deployment/history effects deferred |

### diagnoses.py

| Method | Path | Intended success | Basis / semantics |
|---|---|---|---|
| GET | `/fix-proposals/{proposal_id}` | 200 | FR24-FR25. Internal diagnostic tools are not exposed. |
| POST | `/fix-proposals/{proposal_id}/approve` | 202 | FR25. The Executor applies the approved correction; acceptance does not mean the repair is complete. |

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
- `schemas/configurations.py`: `GeneratedConfigResponse`, `ConfigGenerationResponse`.
- `schemas/deployments.py`: `CreateDeploymentRequest`, `NodeResponse`, `DeploymentResponse`, `DeploymentCheckResponse`.
- `schemas/saved_networks.py`: `SaveNetworkRequest`, `SavedNetworkResponse`, `UpdateSavedNetworkRequest`.
- `schemas/diagnoses.py`: `FixProposalResponse`.

`JobAcceptedResponse` is reused for asynchronous operations; `MessageAcceptedResponse` inherits it. `GeneratedConfigResponse` is shared by generation and saved-network responses. Simple collections use arrays without invented pagination. Domain timestamps retain the diagram's camelCase field names. IDs use strings, consistent with existing `UserResponse`; versions use integers without undocumented bounds. Status fields remain strings, with no invented enums. Undefined changes and component content remain opaque JSON, not executable commands or direct-edit request bodies.

## Unresolved decisions before service integration

- **Knowledge base:** document content input, upload versus text versus replacement, update identity, and Open5GS version selection are unspecified. The route intentionally has no request body contract yet and cannot perform an update. Its declared 202/job response describes the future indexing operation, not an established upload protocol. Administrator enforcement is deferred.
- **Configuration editing (FR20):** specify whether editing occurs in SND or externally after download. No editing endpoint was invented.
- **Configuration generation:** specify which exact version the spec-only generation URL selects, how generation IDs relate to jobs and stored standalone configurations, and how generated-config versions are encoded.
- **Downloads:** archive layout and media type are unspecified. `application/octet-stream` is a generic binary placeholder; ZIP is not required. No file handling is implemented.
- **Shared NetworkSpec:** define the shared Component contract and validation/status vocabulary. The current response includes domain metadata and opaque component objects, without guessing 5G fields.
- **Diffs and fixes:** define machine-readable change representations. The API currently treats changes as JSON. Fix approval declares 202 with a job ID, following asynchronous Executor application; it does not imply completed repair. Rejection is not defined.
- **Jobs:** define status/type/intent vocabularies, missing-field representation and detailed result associations. Current models expose domain fields and steps without inventing execution or cancellation semantics.
- **Deployment resources:** specify reservation units, full allocated-resource representation, and UE registration/connectivity representation. Current responses include the documented nodes plus user/spec associations from FR35; the contract remains incomplete for detailed resource reporting.
- **Saved networks:** define how original request and configuration associations are resolved from the exact spec version, including networks saved before configs exist. The create request uses name and exact spec reference; responses expose request/configuration data required by FR29. Reopening/refinement conversation association remains to be specified.
- **General field conventions:** confirm ID/version formats, nullable fields, and schema payload types with the future shared model. Diagram attributes identify concepts but do not define wire types. Conversation title assignment is unspecified, so creating one requires no body. Authentication/logout mechanism and all authorization remain deferred.

## Verification

Start the application from `backend/` with `.venv/bin/uvicorn app.main:app --reload` and open `http://127.0.0.1:8000/docs`. Swagger loads the 32 operations (31 stubs and health) from `/openapi.json`. Valid requests to stubs return 501; `/health` returns 200. Success codes in Swagger describe future behavior.

No automated test files are included, as requested. Further decisions include explicit-null semantics in partial updates and deletion retention/cascading policies. Saved-network editing changes only its name; specification changes use the conversation refinement workflow.
