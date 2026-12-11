# Diagnosis interface

Sign in through the existing login screen using a backend account. Registration,
login and logout call `/auth/register`, `/auth/login`, `/auth/logout`. The revocable
bearer token is held only in shared React-session memory, never localStorage or
URLs. Reloading requires sign-in again. Authentication failures are explicit.

Implementations displays an additional real deployment list from authenticated
`GET /deployments`, with a diagnosis link per deployment. Existing saved-plan demo
cards remain identified as simulated and do not manufacture deployment inventory.
`/diagnosis` also lists the owner's deployments; users do not paste tokens or UUIDs.
Only running/failed deployments offer Start. Backend authorization is authoritative.

Diagnosis displays observed health, grounded explanation, incomplete results,
checks/metrics and documentary references separately. English text and compact
summaries precede expandable details and complete API JSON. RAG authorization is
an unchecked optional box; `with_rag` is persisted by the API and shown per result.
Authorization does not force retrieval. No repair controls or QoS verdicts exist.

Active history polls every two seconds and stops on terminal states/error/unmount.
Refresh retries; cancellation acts on pending/running jobs. Changing deployment or
leaving aborts pending requests. The shared `PYTHONPATH=.:backend python -m worker.jobs`
consumer is required; #109 provides deployment jobs and the real node inventory.

Validation uses controlled fetch/session tests, production build, ESLint and the
integrated Python/PostgreSQL suite. Browser visual/accessibility testing and a real
browser/API/VM/model session have not been performed. Other chat/saved-plan screens
still include demo flows; this PR connects authentication and Diagnosis, not a
complete replacement of those screens. No model/embedding calls or deployments
were executed as part of this UI review.
