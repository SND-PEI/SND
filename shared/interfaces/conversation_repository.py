"""Persistence of the Planner turns. The transaction belongs to the caller."""
from typing import Protocol
from uuid import UUID

from shared.models.planner_history import HistoryMessage


class ConversationAccessError(RuntimeError):
    """Conversation/user missing or not accessible, without revealing another owner."""


class ConversationRepository(Protocol):
    async def create(self, user_id: UUID, title: str) -> UUID: ...

    async def load(self, user_id: UUID, conversation_id: UUID) -> list[HistoryMessage]:
        """Checks ownership and serializes changes until the transaction ends."""
        ...

    async def append_turn(self, user_id: UUID, conversation_id: UUID,
                          request: str, answer: str) -> None: ...
