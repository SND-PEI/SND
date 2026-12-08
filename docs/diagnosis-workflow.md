# Diagnosis workflow

POST /deployments/{id}/diagnoses accepts only include_peer_checks and returns a
persisted attempt (202). GET /diagnoses/{id} and GET /deployments/{id}/diagnoses
expose owned progress/evidence/results. POST /diagnoses/{id}/cancel cancels a
pending/running attempt. Completed results remain immutable. Cancellation maps
the generic job to failed because the existing job contract has no cancelled
state; the diagnosis retains cancelled explicitly.

The provisioner must populate Deployment.diagnosis_inventory with its actual
[{role, vmid, ip}] result. No public endpoint writes this inventory. Existing
records without registered inventory fail closed (409). Deployment creation/API
itself remains a separate existing stub; this branch does not manufacture targets.

Run the durable queue consumer separately:

    PYTHONPATH=.:backend python -m worker.diagnosis.queue

--once claims at most one pending attempt. Configure DATABASE_URL and existing
SSH/Skynet settings through environment or root .env. The consumer uses the real
DiagnosisAgent and plugin registry. Row locks prevent duplicate claims; one
active request per deployment is enforced under a deployment lock. Network/model
calls execute outside database transactions. Evidence is persisted after tool
completion, and job status tracks execution independently from network health.

Cancellation is polled every half-second and also checked at evidence writes.
An in-flight SSH thread may finish privately under its existing timeouts; it
cannot overwrite the cancelled result. Independent iperf watchdogs remain in
place. Executions left running beyond 660 seconds are failed as timeout by the
consumer's recovery pass, retaining collected evidence. Pending work survives
consumer restarts. There is no periodic network diagnosis or repair operation.

Live VM/Skynet acceptance remains pending in the laboratory stage. This branch
adds orchestration and does not establish that acceptance.
