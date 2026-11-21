from fastapi import APIRouter, status
from fastapi.responses import Response
from app.api.utils import not_implemented
from app.schemas.configurations import (
    ConfigGenerationResponse,
    CreateConfigGenerationRequest,
)
from app.schemas.jobs import JobAcceptedResponse

router = APIRouter(prefix='', tags=['Configurations'], responses={501: {"description": "Not implemented yet"}})


@router.post(
    '/network-specs/{spec_id}/config-generations',
    status_code=status.HTTP_202_ACCEPTED,
    response_model=JobAcceptedResponse,
    summary='Request configuration generation',
    description='UC08; FR19-FR21. Requires a validated specification; the required request body selects the exact version (NetworkSpec.revision). Currently returns 501; business logic is not implemented.',
)
async def generate_configurations(spec_id: str, data: CreateConfigGenerationRequest):
    # TODO: Integrate the configurations service after its contract is specified.
    not_implemented()


@router.get(
    '/config-generations/{generation_id}',
    status_code=status.HTTP_200_OK,
    response_model=ConfigGenerationResponse,
    summary='Retrieve configuration generation results',
    description='UC08; FR19-FR21. Currently returns 501; business logic is not implemented.',
)
async def get_config_generation(generation_id: str):
    # TODO: Integrate the configurations service after its contract is specified.
    not_implemented()


@router.get(
    '/config-generations/{generation_id}/download',
    status_code=status.HTTP_200_OK,
    response_class=Response,
    responses={200: {"content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}}}},
    summary='Download generated configuration files',
    description='UC08; FR20-FR21. Binary response; packaging and exact media type remain unspecified. No files are generated or read by this stub. Currently returns 501; business logic is not implemented.',
)
async def download_configurations(generation_id: str):
    # TODO: Integrate the configurations service after its contract is specified.
    not_implemented()
