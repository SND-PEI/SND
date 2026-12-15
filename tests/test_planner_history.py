import asyncio
from uuid import uuid4
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from shared.interfaces.conversation_repository import ConversationAccessError
from shared.models.planner_history import HistoryMessage
from worker.planner.conversation import PlannerConversation
from worker.planner.client import PlannerError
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


def test_large_context_rejected_before_model_call():
    agent, requests, _, _ = build([])
    with pytest.raises(PlannerError, match='too large'):
        asyncio.run(agent.run('Hello', history=[HistoryMessage(role='user', content='x'*64000)]))
    assert requests == []


def test_history_window_keeps_recent_complete_turns():
    agent, requests, _, _ = build([completion(content='ok')])
    history = [HistoryMessage(role=role, content=f'{i}-{role}')
               for i in range(25) for role in ('user','assistant')]
    asyncio.run(agent.run('next', history=history))
    assert requests[0]['messages'][1]['content'] == '5-user'
    assert len(requests[0]['messages']) == 42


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


def test_service_creates_new_conversation():
    repo, agent = AsyncMock(), AsyncMock()
    repo.create.return_value, user = uuid4(), uuid4()
    repo.load.return_value = []
    agent.run.return_value = 'Olá'
    result = asyncio.run(PlannerConversation(agent, repo).run(user, 'Rede'))
    repo.create.assert_awaited_once_with(user, 'Rede')
    assert result.conversation_id == repo.create.return_value


def test_access_denied_never_calls_model_or_saves():
    repo, agent = AsyncMock(), AsyncMock()
    repo.load.side_effect = ConversationAccessError('Unavailable')
    with pytest.raises(ConversationAccessError):
        asyncio.run(PlannerConversation(agent, repo).run(uuid4(), 'Hello', uuid4()))
    agent.run.assert_not_awaited()
    repo.append_turn.assert_not_awaited()


def test_failed_model_does_not_save_partial_turn():
    repo, agent = AsyncMock(), AsyncMock()
    repo.load.return_value = []
    agent.run.side_effect = PlannerError('timeout')
    with pytest.raises(PlannerError):
        asyncio.run(PlannerConversation(agent, repo).run(uuid4(), 'Hello', uuid4()))
    repo.append_turn.assert_not_awaited()


def test_interactive_demo_remembers_messages(monkeypatch, capsys):
    from worker.planner import __main__ as cli
    from unittest.mock import Mock
    agent = AsyncMock()
    snapshots = []
    async def respond(request, *, history):
        snapshots.append((request, list(history)))
        return 'Resposta ' + request
    agent.run.side_effect = respond
    registry = Mock()
    registry.load = AsyncMock()
    monkeypatch.setattr(cli, 'create_registry', lambda repo: registry)
    monkeypatch.setattr(cli, 'PlannerAgent', lambda *args: agent)
    monkeypatch.setattr(cli.SkynetSettings, 'from_env', lambda: Mock())
    replies = iter(['10 UEs','E duas slices','/sair'])
    monkeypatch.setattr('builtins.input', lambda prompt: next(replies))
    asyncio.run(cli.run(None, True, chat=True))
    assert snapshots[0][1] == []
    assert [m.content for m in snapshots[1][1]] == ['10 UEs','Resposta 10 UEs']
    assert 'apenas nesta sessão' in capsys.readouterr().out
