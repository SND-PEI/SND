from fastapi import APIRouter, status
from app.api.utils import not_implemented
from app.schemas.jobs import JobAcceptedResponse

router = APIRouter(prefix='/admin/knowledge', tags=['Administration'], responses={501: {"description": "Not implemented yet"}})


@router.post(
    '/documents',
    status_code=status.HTTP_202_ACCEPTED,
    response_model=JobAcceptedResponse,
    summary='Request a technical knowledge base update',
    description='UC15; FR33-FR34. Contract incomplete: document input, upload/replacement semantics and supported Open5GS version selection require specification. No mandatory upload mechanism is defined. Future processing must enforce administrator access and update the RAG index automatically. Currently returns 501; business logic is not implemented.',
)
async def update_knowledge_documents():
    # TODO: Integrate the admin service after its contract is specified.
    not_implemented()
