from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select
from app.api.dependencies import DB, CurrentUser, owned
from app.models.deployment import Deployment, DeploymentCheck, Node
from app.models.job import Job
from app.models.network_spec import NetworkSpecVersion
from app.repositories.network_specs import get_version, validated_spec
from app.schemas.deployments import (
    CreateDeploymentRequest,
    DeploymentAcceptedResponse,
    DeploymentCheckResponse,
    DeploymentResponse,
)
from app.schemas.jobs import JobAcceptedResponse

router = APIRouter(prefix='/deployments', tags=['Deployments'], responses={501: {"description": "Not implemented yet"}})


async def deployment_response(db, row):
    nodes = await db.scalars(select(Node).where(Node.deployment_id == row.id).order_by(Node.name))
    # The network's name from the spec, so the UI can show "office-5g v2" instead of the spec id.
    spec_name = await db.scalar(select(NetworkSpecVersion.spec_data["name"].astext).where(
        NetworkSpecVersion.spec_id == row.spec_id, NetworkSpecVersion.version == row.version))
    return {"id": str(row.id), "spec_id": str(row.spec_id), "spec_name": spec_name, "version": row.version,
            "user_id": str(row.user_id),
            "job_id": str(row.job_id) if row.job_id else None, "status": row.status,
            "startedAt": row.started_at, "stoppedAt": row.stopped_at, "error_lines": row.error_lines or [],
            "nodes": [{"name": n.name, "type": n.type, "address": n.address, "vmid": n.vmid,
                       "state": n.state, "created_by": n.created_by} for n in nodes]}


@router.post(
    '',
    status_code=status.HTTP_202_ACCEPTED,
    response_model=DeploymentAcceptedResponse,
    summary='Request deployment of an approved specification',
    description='UC09, UC14; FR10, FR18, FR22-FR27, FR31, FR35. Requires validation and exact-version approval. '
                'Acceptance does not mean deployment is complete: the worker runs the job; follow it in '
                'GET /jobs/{job_id}/steps and GET /deployments/{deployment_id}. '
                '409 if the version already has a pending, deploying or running deployment.',
)
async def create_deployment(data: CreateDeploymentRequest, db: DB, user: CurrentUser):
    # Locked: two quick requests (a double click) can't both pass the check below.
    row = await get_version(db, data.spec_id, data.version, user.id, lock=True)
    validated_spec(row)
    if row.approved_at is None:
        raise HTTPException(409, "Specification version is not approved")
    active = await db.scalar(select(Deployment.id).where(
        Deployment.spec_id == row.spec_id, Deployment.version == row.version,
        Deployment.status.in_(("pending", "deploying", "running"))).limit(1))
    if active is not None:
        raise HTTPException(409, "This version already has a pending or running deployment")
    job = Job(user_id=user.id, type="deployment")
    db.add(job)
    await db.flush()
    deployment = Deployment(user_id=user.id, spec_id=row.spec_id, version=row.version, job_id=job.id, status="pending")
    db.add(deployment)
    await db.flush()
    return {"deployment_id": str(deployment.id), "job_id": str(job.id)}


@router.get(
    '/{deployment_id}',
    status_code=status.HTTP_200_OK,
    response_model=DeploymentResponse,
    summary='Retrieve deployment status and infrastructure',
    description='UC10; FR27, FR35. Status, error lines and the deployment\'s VMs (nodes).',
)
async def get_deployment(deployment_id: str, db: DB, user: CurrentUser):
    return await deployment_response(db, await owned(db, Deployment, deployment_id, user.id))


@router.get(
    '/{deployment_id}/checks',
    status_code=status.HTTP_200_OK,
    response_model=list[DeploymentCheckResponse],
    summary='Retrieve runtime validation results',
    description='UC09-UC10; FR24-FR25, FR27. Runtime checks of the last deploy, one per check and target.',
)
async def get_deployment_checks(deployment_id: str, db: DB, user: CurrentUser):
    row = await owned(db, Deployment, deployment_id, user.id)
    checks = await db.scalars(select(DeploymentCheck).where(DeploymentCheck.deployment_id == row.id)
                              .order_by(DeploymentCheck.name, DeploymentCheck.target))
    return [{"name": c.name, "target": c.target, "passed": c.passed, "detail": c.detail} for c in checks]


@router.post(
    '/{deployment_id}/stop',
    status_code=status.HTTP_202_ACCEPTED,
    response_model=JobAcceptedResponse,
    summary='Request network shutdown and resource release',
    description='UC11; FR28, FR35. Stops the network, deletes its VMs and releases their resources. Stopped networks are not restarted; a new deployment is required. Acceptance does not mean resources have been released: the worker deletes the VMs; follow it in GET /jobs/{job_id}. A failed stop leaves the deployment failed with the VMs it could not delete, so stop can be retried.',
)
async def stop_deployment(deployment_id: str, db: DB, user: CurrentUser):
    row = await owned(db, Deployment, deployment_id, user.id, lock=True)
    if row.status not in ("running", "failed"):
        raise HTTPException(409, f"Deployment is {row.status}; only a running or failed deployment can be stopped")
    job = Job(user_id=user.id, type="stop")
    db.add(job)
    await db.flush()
    row.job_id = job.id  # the deployment's current job: the frontend follows the stop like the deploy
    row.status = "stopping"
    await db.flush()
    return {"job_id": str(job.id)}


@router.get(
    '',
    status_code=status.HTTP_200_OK,
    response_model=list[DeploymentResponse],
    summary='List the current user’s deployments',
    description='Retrieve the current user\'s deployments for the status overview.',
)
async def list_deployments(db: DB, user: CurrentUser):
    rows = await db.scalars(select(Deployment).where(Deployment.user_id == user.id)
                            .order_by(Deployment.started_at.desc().nulls_first()))
    return [await deployment_response(db, row) for row in rows]
