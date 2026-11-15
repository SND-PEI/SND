from datetime import datetime
from pydantic import BaseModel
from app.schemas.jobs import JobAcceptedResponse


class CreateMessageRequest(BaseModel):
    text: str


class ConversationResponse(BaseModel):
    id: str
    title: str
    createdAt: datetime
    # Current plan, absent until planning produces a specification.
    spec_id: str | None = None
    spec_version: int | None = None


class MessageResponse(BaseModel):
    id: str
    # Exact plan produced by this reply, if any.
    spec_id: str | None = None
    spec_version: int | None = None
    sender: str
    text: str
    sentAt: datetime


class MessageAcceptedResponse(JobAcceptedResponse):
    """Identifies asynchronous message processing, not its completion."""
