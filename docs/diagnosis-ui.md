# Diagnosis UI

Route /diagnosis uses the actual same-origin /api proxy. No simulated diagnostic
results or localStorage token persistence are introduced. The existing frontend
login remains a demonstration; supply a real backend bearer token in the page.
It stays in React memory and is cleared by Disconnect or leaving the page.

Select an owned deployment UUID, load its latest 20 diagnoses, optionally request
initial peer checks and start a diagnosis. Active results refresh every two
seconds; refreshing stops after completion/error/unmount. Retry uses Atualizar.
Cancel acts on the selected active diagnosis. Consumer must run separately:
PYTHONPATH=.:backend python -m worker.diagnosis.queue

The provisioner must register Deployment.diagnosis_inventory. Missing inventory,
unavailable deployments and duplicate active requests produce a visible 409
message; the UI cannot supply SSH hosts, VM IDs or commands. The backend deployment
listing endpoint remains a stub, so selection is currently by actual UUID rather
than an invented deployment dropdown.

Evidence includes tool/role, status, targets, coverage, metrics with units, and
expandable per-pair raw observations. Documentary sources/citations are separate.
Empty, loading, authentication, API failure and incomplete-result states are
explicit. React renders document/log content as text, never raw HTML. There are
no repair controls or performance acceptance thresholds.

Verification: npm ci --ignore-scripts; npm run build; npm run lint; node --test
frontend/tests/diagnosis-api.test.js (run at repository root for the node command).
Build/lint and controlled fetch tests passed. Browser visual/accessibility and
real authenticated VM/Skynet acceptance are still pending. Manually check keyboard
navigation and 320/768/1024/1440px widths, loading/errors, ownership, cancellation,
metrics and cited sources. Existing dependency audit findings were reported by
npm ci; package/lock versions were not changed by this feature.

Depends on the existing Diagnosis workflow/RAG branches. No merge is performed.

The default result view shows the diagnostic text and a short summary of recorded
checks and iPerf measurements. Test details and the complete API result JSON are
collapsed and can be opened explicitly. This presentation does not run extra tests
or change the agent assessment, evidence contracts or performance criteria.
