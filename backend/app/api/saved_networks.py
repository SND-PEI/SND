from fastapi import APIRouter, status
from app.api.utils import not_implemented
from app.schemas.saved_networks import (
    SaveNetworkRequest,
    SavedNetworkResponse,
    UpdateSavedNetworkRequest,
)

router = APIRouter(prefix='/saved-networks', tags=['Saved networks'], responses={501: {"description": "Not implemented yet"}})


@router.post(
    '/',
    status_code=status.HTTP_201_CREATED,
    response_model=SavedNetworkResponse,
    summary='Save a network plan for reuse',
    description='UC12; FR29, FR32. Preserve the request, exact specification and associated configurations. Currently returns 501; business logic is not implemented.',
)
async def save_network(data: SaveNetworkRequest):
    # TODO: Integrate the saved_networks service after its contract is specified.
    not_implemented()


@router.get(
    '/',
    status_code=status.HTTP_200_OK,
    response_model=list[SavedNetworkResponse],
    summary='List the current user’s saved networks',
    description='UC13; FR30, FR32. Ownership enforcement is deferred. Currently returns 501; business logic is not implemented.',
)
async def list_saved_networks():
    # TODO: Integrate the saved_networks service after its contract is specified.
    not_implemented()


@router.get(
    '/{network_id}',
    status_code=status.HTTP_200_OK,
    response_model=SavedNetworkResponse,
    summary='Reopen a saved network',
    description='UC13-UC14; FR30-FR32. Refinement uses conversations; redeployment uses deployments. Currently returns 501; business logic is not implemented.',
)
async def get_saved_network(network_id: str):
    # TODO: Integrate the saved_networks service after its contract is specified.
    not_implemented()


@router.patch(
    '/{network_id}',
    status_code=status.HTTP_200_OK,
    response_model=SavedNetworkResponse,
    summary='Update a saved network',
    description='Partially update saved-network metadata (name only). NetworkSpec changes use the existing conversation refinement/versioning workflow; this operation does not overwrite specification versions. Currently returns 501.',
)
async def update_saved_network(network_id: str, data: UpdateSavedNetworkRequest):
    # TODO: Integrate saved_network_service using only explicitly supplied metadata.
    not_implemented()


@router.delete(
    '/{network_id}',
    status_code=status.HTTP_204_NO_CONTENT,
    summary='Delete a saved network',
    description='Request deletion of a saved network owned by the user. Effects on deployments and historical records remain unspecified. Currently returns 501.',
)
async def delete_saved_network(network_id: str):
    # TODO: Integrate saved_network_service after deletion business rules are defined.
    not_implemented()
