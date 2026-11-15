from fastapi import APIRouter, status
from app.api.utils import not_implemented
from app.schemas.deployments import (
    CreateDeploymentRequest,
    DeploymentCheckResponse,
    DeploymentResponse,
)
from app.schemas.jobs import JobAcceptedResponse

router = APIRouter(prefix='/deployments', tags=['Deployments'], responses={501: {"description": "Not implemented yet"}})


@router.post(
    '/',
    status_code=status.HTTP_202_ACCEPTED,
    response_model=JobAcceptedResponse,
    summary='Request deployment of an approved specification',
    description='UC09, UC14; FR10, FR18, FR22-FR27, FR31, FR35. Requires validation and exact-version approval. Acceptance does not mean deployment is complete. Currently returns 501; business logic is not implemented.',
)
async def create_deployment(data: CreateDeploymentRequest):
    # TODO: Integrate the deployments service after its contract is specified.
    not_implemented()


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
