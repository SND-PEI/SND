"""Histórico do Planner nas tabelas existentes, com isolamento por proprietário."""
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.conversation import Conversation, Message
from app.models.user import User
from shared.interfaces.conversation_repository import ConversationAccessError
from shared.models.planner_history import HistoryMessage


class SQLAlchemyConversationRepository:
    def __init__(self, db: AsyncSession, *, history_limit: int = 40):
        if history_limit < 2:
            raise ValueError("history_limit must be at least 2")
        self.db = db
        self.history_limit = history_limit

    async def create(self, user_id: UUID, title: str) -> UUID:
        if await self.db.get(User, user_id) is None:
            raise ConversationAccessError("User or conversation unavailable.")
        conversation = Conversation(user_id=user_id, title=title[:255])
        self.db.add(conversation)
        await self.db.flush()
        return conversation.id

    async def _owned(self, user_id: UUID, conversation_id: UUID) -> Conversation:
        # NOWAIT rejeita um segundo pedido concorrente em vez de manter workers à espera.
        conversation = await self.db.scalar(select(Conversation).where(
            Conversation.id == conversation_id, Conversation.user_id == user_id,
        ).with_for_update(nowait=True))
        if conversation is None:
            raise ConversationAccessError("User or conversation unavailable.")
        return conversation

    async def load(self, user_id: UUID, conversation_id: UUID) -> list[HistoryMessage]:
        await self._owned(user_id, conversation_id)
        result = await self.db.scalars(select(Message).where(
            Message.conversation_id == conversation_id,
            Message.sender.in_(("user", "assistant")),
        ).order_by(Message.sent_at.desc(), Message.id.desc()).limit(self.history_limit))
        rows = list(reversed(result.all()))
        # Não começar o contexto cortado com uma resposta sem a pergunta correspondente.
        while rows and rows[0].sender != "user":
            rows.pop(0)
        return [HistoryMessage(role=row.sender, content=row.text) for row in rows]

    async def append_turn(self, user_id: UUID, conversation_id: UUID,
                          request: str, answer: str) -> None:
        await self._owned(user_id, conversation_id)
        # sent_at tem default now() na BD, constante na transação: atribuir ordem explícita.
        latest = await self.db.scalar(select(Message.sent_at).where(
            Message.conversation_id == conversation_id,
        ).order_by(Message.sent_at.desc()).limit(1))
        now = datetime.now(timezone.utc)
        if latest is not None:
            now = max(now, latest + timedelta(microseconds=1))
        self.db.add_all([
            Message(conversation_id=conversation_id, sender="user", text=request, sent_at=now),
            Message(conversation_id=conversation_id, sender="assistant", text=answer,
                    sent_at=now + timedelta(microseconds=1)),
        ])
        await self.db.flush()
