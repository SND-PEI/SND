from fastapi import APIRouter, status
from app.api.utils import not_implemented
from app.schemas.jobs import (
    JobResponse,
    JobStepResponse,
)

router = APIRouter(prefix='/jobs', tags=['Jobs'], responses={501: {"description": "Not implemented yet"}})


@router.get(
    '/{job_id}',
    status_code=status.HTTP_200_OK,
    response_model=JobResponse,
    summary='Retrieve asynchronous operation progress',
    description='NFR06, NFR08, NFR11, NFR12; FR35. Status vocabulary remains unspecified. Currently returns 501; business logic is not implemented.',
)
async def get_job(job_id: str):
    # TODO: Integrate the jobs service after its contract is specified.
    not_implemented()


@router.get(
    '/{job_id}/steps',
    status_code=status.HTTP_200_OK,
    response_model=list[JobStepResponse],
    summary='Retrieve job execution steps',
    description='NFR06, NFR08, NFR11, NFR12; FR35. Currently returns 501; business logic is not implemented.',
)
async def get_job_steps(job_id: str):
    # TODO: Integrate the jobs service after its contract is specified.
    not_implemented()
