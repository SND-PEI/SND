from fastapi import APIRouter, status
from app.api.utils import not_implemented
from app.schemas.diagnoses import (
    FixProposalResponse,
)
from app.schemas.jobs import JobAcceptedResponse

router = APIRouter(prefix='', tags=['Diagnoses'], responses={501: {"description": "Not implemented yet"}})


@router.get(
    '/fix-proposals/{proposal_id}',
    status_code=status.HTTP_200_OK,
    response_model=FixProposalResponse,
    summary='Review a proposed deployment correction',
    description='FR24-FR25. Internal diagnostic tools are not exposed. Currently returns 501; business logic is not implemented.',
)
async def get_fix_proposal(proposal_id: str):
    # TODO: Integrate the diagnoses service after its contract is specified.
    not_implemented()


@router.post(
    '/fix-proposals/{proposal_id}/approve',
    status_code=status.HTTP_202_ACCEPTED,
    response_model=JobAcceptedResponse,
    summary='Approve a correction for asynchronous execution',
    description='FR25. The Executor applies the approved correction; acceptance does not mean the repair is complete. Currently returns 501; business logic is not implemented.',
)
async def approve_fix_proposal(proposal_id: str):
    # TODO: Integrate the diagnoses service after its contract is specified.
    not_implemented()


@router.post(
    '/fix-proposals/{proposal_id}/reject',
    status_code=status.HTTP_200_OK,
    response_model=FixProposalResponse,
    summary='Reject a proposed correction',
    description='Records rejection without applying the correction or starting a deployment. Currently returns 501; business logic is not implemented.',
)
async def reject_fix_proposal(proposal_id: str):
    # TODO: Integrate the diagnoses service.
    not_implemented()
