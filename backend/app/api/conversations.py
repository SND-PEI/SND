from fastapi import APIRouter
from sqlalchemy import select
from app.api.dependencies import DB, CurrentUser, owned
from app.models.conversation import Conversation, Message
from app.models.network_spec import NetworkSpecModel, NetworkSpecVersion
from app.models.job import Job
from app.schemas.conversations import ConversationResponse, CreateMessageRequest, MessageAcceptedResponse, MessageResponse

router = APIRouter(prefix="/conversations", tags=["Conversations"])
NEW_TITLE = "New conversation"
TITLE_LENGTH = 60


async def conversation_response(db, row):
    plan = (await db.execute(select(NetworkSpecVersion.spec_id, NetworkSpecVersion.version)
        .join(NetworkSpecModel).where(NetworkSpecModel.conversation_id == row.id)
        .order_by(NetworkSpecVersion.created_at.desc(), NetworkSpecVersion.version.desc()).limit(1))).first()
    return {"id": str(row.id), "title": row.title, "createdAt": row.created_at,
            "spec_id": str(plan.spec_id) if plan else None, "spec_version": plan.version if plan else None}


@router.post("", status_code=201, response_model=ConversationResponse, summary="Create a network conversation", description="Create a conversation owned by the authenticated user.")
async def create_conversation(db: DB, user: CurrentUser):
    row = Conversation(user_id=user.id, title=NEW_TITLE)
    db.add(row)
    await db.flush()
    return await conversation_response(db, row)


@router.get("", response_model=list[ConversationResponse], summary="List conversations", description="List only the authenticated user's conversations.")
async def list_conversations(db: DB, user: CurrentUser):
    rows = await db.scalars(select(Conversation).where(Conversation.user_id == user.id).order_by(Conversation.created_at.desc(), Conversation.id))
    return [await conversation_response(db, row) for row in rows]


@router.get("/{conversation_id}", response_model=ConversationResponse, summary="Retrieve a conversation", description="Retrieve a conversation owned by the authenticated user.")
async def get_conversation(conversation_id: str, db: DB, user: CurrentUser):
    return await conversation_response(db, await owned(db, Conversation, conversation_id, user.id))


@router.post("/{conversation_id}/messages", status_code=202, response_model=MessageAcceptedResponse, summary="Send a network request or refinement", description="Persist the message and a pending planning job. Planner execution is integrated separately.")
async def send_message(conversation_id: str, data: CreateMessageRequest, db: DB, user: CurrentUser):
    row = await owned(db, Conversation, conversation_id, user.id)
    if row.title == NEW_TITLE:  # the first message names the conversation
        first_line = data.text.strip().splitlines()[0] if data.text.strip() else NEW_TITLE
        row.title = first_line if len(first_line) <= TITLE_LENGTH else first_line[:TITLE_LENGTH].rstrip() + "…"
    message = Message(conversation_id=row.id, sender="user", text=data.text)
    db.add(message)
    await db.flush()
    job = Job(user_id=user.id, conversation_id=row.id, triggering_message_id=message.id, type="planning")
    db.add(job)
    await db.flush()
    return {"job_id": str(job.id)}


@router.get("/{conversation_id}/messages", response_model=list[MessageResponse], summary="Retrieve conversation messages", description="Retrieve messages in chronological order, restricted to the conversation owner.")
async def get_messages(conversation_id: str, db: DB, user: CurrentUser):
    row = await owned(db, Conversation, conversation_id, user.id)
    messages = await db.scalars(select(Message).where(Message.conversation_id == row.id).order_by(Message.sent_at, Message.id))
    return [{"id": str(m.id), "sender": m.sender, "text": m.text, "sentAt": m.sent_at,
             "spec_id": str(m.spec_id) if m.spec_id else None, "spec_version": m.spec_version} for m in messages]
