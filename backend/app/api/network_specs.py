from fastapi import APIRouter, status
from app.api.utils import not_implemented
from app.schemas.network_specs import (
    ApprovalResponse,
    NetworkSpecDiffResponse,
    NetworkSpecResponse,
    NetworkSpecVersionResponse,
)

router = APIRouter(prefix='/network-specs', tags=['Network specifications'], responses={501: {"description": "Not implemented yet"}})


@router.get(
    '/{spec_id}',
    status_code=status.HTTP_200_OK,
    response_model=NetworkSpecResponse,
    summary='Retrieve a network specification',
    description='UC04-UC07; FR05-FR18. Currently returns 501; business logic is not implemented.',
)
async def get_network_spec(spec_id: str):
    # TODO: Integrate the network_specs service after its contract is specified.
    not_implemented()


@router.get(
    '/{spec_id}/versions/{version}',
    status_code=status.HTTP_200_OK,
    response_model=NetworkSpecVersionResponse,
    summary='Retrieve an exact specification version',
    description='UC06-UC07; FR16, FR18. Currently returns 501; business logic is not implemented.',
)
async def get_network_spec_version(spec_id: str, version: int):
    # TODO: Integrate the network_specs service after its contract is specified.
    not_implemented()


@router.get(
    '/{spec_id}/versions/{version}/diff',
    status_code=status.HTTP_200_OK,
    response_model=NetworkSpecDiffResponse,
    summary='Review changes from the previous version',
    description='UC07; FR16. Diff format remains to be specified. Currently returns 501; business logic is not implemented.',
)
async def get_network_spec_diff(spec_id: str, version: int):
    # TODO: Integrate the network_specs service after its contract is specified.
    not_implemented()


@router.post(
    '/{spec_id}/versions/{version}/approve',
    status_code=status.HTTP_200_OK,
    response_model=ApprovalResponse,
    summary='Approve an exact specification version',
    description='UC06, UC09; FR18. Records approval; does not start deployment or bypass validation. Currently returns 501; business logic is not implemented.',
)
async def approve_network_spec(spec_id: str, version: int):
    # TODO: Integrate the network_specs service after its contract is specified.
    not_implemented()


@router.get(
    '/{spec_id}/versions',
    status_code=status.HTTP_200_OK,
    response_model=list[NetworkSpecVersionResponse],
    summary='List specification versions',
    description='Retrieve the available revisions for review. Currently returns 501; business logic is not implemented.',
)
async def list_network_spec_versions(spec_id: str):
    # TODO: Integrate the network_specs service.
    not_implemented()
