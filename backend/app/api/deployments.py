from fastapi import APIRouter, HTTPException, status
from app.api.dependencies import DB, CurrentUser
from app.api.utils import not_implemented
from app.models.deployment import Deployment
from app.models.job import Job
from app.repositories.network_specs import get_version, validated_spec
from app.schemas.deployments import (
    CreateDeploymentRequest,
    DeploymentAcceptedResponse,
    DeploymentCheckResponse,
    DeploymentResponse,
)
from app.schemas.jobs import JobAcceptedResponse

router = APIRouter(prefix='/deployments', tags=['Deployments'], responses={501: {"description": "Not implemented yet"}})


@router.post(
    '',
    status_code=status.HTTP_202_ACCEPTED,
    response_model=DeploymentAcceptedResponse,
    summary='Request deployment of an approved specification',
    description='UC09, UC14; FR10, FR18, FR22-FR27, FR31, FR35. Requires validation and exact-version approval. '
                'Acceptance does not mean deployment is complete: the worker runs the job; follow it in '
                'GET /jobs/{job_id}/steps and GET /deployments/{deployment_id}.',
)
async def create_deployment(data: CreateDeploymentRequest, db: DB, user: CurrentUser):
    row = await get_version(db, data.spec_id, data.version, user.id)
    validated_spec(row)
    if row.approved_at is None:
        raise HTTPException(409, "Specification version is not approved")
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
    description='UC10; FR27, FR35. Currently returns 501; business logic is not implemented.',
)
async def get_deployment(deployment_id: str):
    # TODO: Integrate the deployments service after its contract is specified.
    not_implemented()


@router.get(
    '/{deployment_id}/checks',
    status_code=status.HTTP_200_OK,
    response_model=list[DeploymentCheckResponse],
    summary='Retrieve runtime validation results',
    description='UC09-UC10; FR24-FR25, FR27. Currently returns 501; business logic is not implemented.',
)
async def get_deployment_checks(deployment_id: str):
    # TODO: Integrate the deployments service after its contract is specified.
    not_implemented()


@router.post(
    '/{deployment_id}/stop',
    status_code=status.HTTP_202_ACCEPTED,
    response_model=JobAcceptedResponse,
    summary='Request network shutdown and resource release',
    description='UC11; FR28, FR35. Stops the network, deletes its VMs and releases their resources. Stopped networks are not restarted; a new deployment is required. Acceptance does not mean resources have been released. Currently returns 501; business logic is not implemented.',
)
async def stop_deployment(deployment_id: str):
    # TODO: Integrate the deployments service after its contract is specified.
    not_implemented()


@router.get(
    '',
    status_code=status.HTTP_200_OK,
    response_model=list[DeploymentResponse],
    summary='List the current user’s deployments',
    description='Retrieve deployments for the status overview. Ownership enforcement is deferred. Currently returns 501; business logic is not implemented.',
)
async def list_deployments():
    # TODO: Integrate the deployments service.
    not_implemented()
