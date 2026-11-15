from fastapi import APIRouter, status
from app.api.utils import not_implemented
from app.schemas.conversations import (
    ConversationResponse,
    CreateMessageRequest,
    MessageAcceptedResponse,
    MessageResponse,
)

router = APIRouter(prefix='/conversations', tags=['Conversations'], responses={501: {"description": "Not implemented yet"}})


@router.post(
    '/',
    status_code=status.HTTP_201_CREATED,
    response_model=ConversationResponse,
    summary='Create a network conversation',
    description='UC04-UC05, UC07; FR04, FR06, FR12-FR17. No creation body is specified. Currently returns 501; business logic is not implemented.',
)
async def create_conversation():
    # TODO: Integrate the conversations service after its contract is specified.
    not_implemented()


@router.get(
    '/{conversation_id}',
    status_code=status.HTTP_200_OK,
    response_model=ConversationResponse,
    summary='Retrieve a conversation',
    description='UC04-UC05, UC07; FR04, FR06, FR12-FR17. Currently returns 501; business logic is not implemented.',
)
async def get_conversation(conversation_id: str):
    # TODO: Integrate the conversations service after its contract is specified.
    not_implemented()


@router.post(
    '/{conversation_id}/messages',
    status_code=status.HTTP_202_ACCEPTED,
    response_model=MessageAcceptedResponse,
    summary='Send a network request or refinement',
    description='UC04-UC05, UC07; FR04, FR06, FR12-FR17. Accepts requests, clarification replies and refinement instructions; processing is asynchronous. Currently returns 501; business logic is not implemented.',
)
async def send_message(conversation_id: str, data: CreateMessageRequest):
    # TODO: Integrate the conversations service after its contract is specified.
    not_implemented()


@router.get(
    '/{conversation_id}/messages',
    status_code=status.HTTP_200_OK,
    response_model=list[MessageResponse],
    summary='Retrieve conversation messages',
    description='UC04-UC05, UC07; FR04, FR06, FR12-FR17. Currently returns 501; business logic is not implemented.',
)
async def get_messages(conversation_id: str):
    # TODO: Integrate the conversations service after its contract is specified.
    not_implemented()


@router.get(
    '',
    status_code=status.HTTP_200_OK,
    response_model=list[ConversationResponse],
    summary='List the current user’s conversations',
    description='Supports the conversation sidebar. Ownership enforcement is deferred. Currently returns 501; business logic is not implemented.',
)
async def list_conversations():
    # TODO: Integrate the conversations service.
    not_implemented()
