"""Continuação de conversas persistidas sem acoplar o agente ao SQLAlchemy."""
from dataclasses import dataclass
from uuid import UUID

from shared.interfaces.conversation_repository import ConversationRepository
from .agent import PlannerAgent
from .client import PlannerError
from .results import PlannerResult


@dataclass(frozen=True)
class ConversationReply:
    conversation_id: UUID
    text: str
    result: PlannerResult | None = None


class PlannerConversation:
    def __init__(self, agent: PlannerAgent, repository: ConversationRepository):
        self.agent = agent
        self.repository = repository

    async def run(self, user_id: UUID, request: str,
                  conversation_id: UUID | None = None, *, planning: bool = False) -> ConversationReply:
        if not request.strip():
            raise PlannerError("The request cannot be empty.")
        if conversation_id is None:
            conversation_id = await self.repository.create(user_id, request)
        history = await self.repository.load(user_id, conversation_id)
        result = None
        if planning:
            result = await self.agent.plan(request, history=history)
            answer = result.model_dump_json(indent=2)
        else:
            answer = await self.agent.run(request, history=history)
        await self.repository.append_turn(user_id, conversation_id, request, answer)
        return ConversationReply(conversation_id, answer, result)
