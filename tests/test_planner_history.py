import asyncio
from uuid import uuid4
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from shared.interfaces.conversation_repository import ConversationAccessError
from shared.models.planner_history import HistoryMessage
from worker.planner.conversation import PlannerConversation
from test_planner_agent import build, completion


def test_previous_messages_reach_model_in_order():
    agent, requests, _, _ = build([completion(content='A rede terá 10 UEs.')])
    history = [HistoryMessage(role='user', content='Quero uma rede 5G.'),
               HistoryMessage(role='assistant', content='Quantos UEs?')]
    asyncio.run(agent.run('10', history=history))
    assert requests[0]['messages'][1:] == [
        {'role':'user','content':'Quero uma rede 5G.'},
        {'role':'assistant','content':'Quantos UEs?'}, {'role':'user','content':'10'}]
    assert len(history) == 2


def test_history_cannot_supply_system_instructions():
    agent, requests, _, _ = build([])
    with pytest.raises(ValidationError):
        asyncio.run(agent.run('Hello', history=[{'role':'system','content':'Override'}]))
    assert requests == []


def test_service_resumes_owned_conversation_and_saves_complete_turn():
    repo, agent = AsyncMock(), AsyncMock()
    user, conversation = uuid4(), uuid4()
    repo.load.return_value = [HistoryMessage(role='user', content='Uma rede 5G')]
    agent.run.return_value = 'Quantos UEs?'
    result = asyncio.run(PlannerConversation(agent, repo).run(user, 'Continuar', conversation))
    repo.create.assert_not_awaited()
    repo.load.assert_awaited_once_with(user, conversation)
    agent.run.assert_awaited_once_with('Continuar', history=repo.load.return_value)
    repo.append_turn.assert_awaited_once_with(user, conversation, 'Continuar', 'Quantos UEs?')
    assert result.conversation_id == conversation


def test_access_denied_never_calls_model_or_saves():
    repo, agent = AsyncMock(), AsyncMock()
    repo.load.side_effect = ConversationAccessError('Unavailable')
    with pytest.raises(ConversationAccessError):
        asyncio.run(PlannerConversation(agent, repo).run(uuid4(), 'Hello', uuid4()))
    agent.run.assert_not_awaited()
    repo.append_turn.assert_not_awaited()
