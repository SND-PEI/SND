"""Persistência dos turnos do Planner. A transação pertence ao chamador."""
from typing import Protocol
from uuid import UUID

from shared.models.planner_history import HistoryMessage


class ConversationAccessError(RuntimeError):
    """Conversa/utilizador inexistente ou sem acesso, sem revelar outro proprietário."""


class ConversationRepository(Protocol):
    async def create(self, user_id: UUID, title: str) -> UUID: ...

    async def load(self, user_id: UUID, conversation_id: UUID) -> list[HistoryMessage]:
        """Verifica propriedade e serializa alterações até terminar a transação."""
        ...

    async def append_turn(self, user_id: UUID, conversation_id: UUID,
                          request: str, answer: str) -> None: ...
