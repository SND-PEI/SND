"""The tool loop and the conversation history."""
import asyncio
import json
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from pydantic import ValidationError

from shared.interfaces.conversation_repository import ConversationAccessError
from shared.models.planner_history import HistoryMessage
from tests.planner.helpers import build_agent, call, completion
from worker.planner.client import PlannerError, SkynetClient, SkynetSettings
from worker.planner.conversation import PlannerConversation


def test_complete_tool_loop_and_followup_protocol():
    agent, requests, read, write = build_agent([
        completion(calls=[call()]), completion(content='O nó tem 32 CPUs lógicos.')])
    assert asyncio.run(agent.run('Consulta recursos')) == 'O nó tem 32 CPUs lógicos.'
    read.assert_awaited_once()
    write.assert_not_awaited()
    assert requests[0]['stream'] is False
    assert requests[0]['model'] == 'qwen3.8-27b'
    assert [t['function']['name'] for t in requests[0]['tools']] == ['proxmox__get_resources']
    followup = requests[1]['messages']
    assert followup[-2]['tool_calls'][0]['id'] == 'call-1'
    assert followup[-1]['role'] == 'tool'
    assert followup[-1]['tool_call_id'] == 'call-1'
    assert json.loads(followup[-1]['content']) == {'ok': True, 'data': {'cpu_logical_count': 32}}
    assert 'reasoning_content' not in followup[-2]


@pytest.mark.parametrize('tool_call', [call(arguments='{'), call(arguments='[]'),
    call(arguments='{"unexpected": 1}'), call(arguments='{"x": NaN}'),
    call(name='proxmox__delete_vm'), call(name='missing')])
def test_invalid_calls_never_reach_handlers(tool_call):
    agent, requests, read, write = build_agent([completion(calls=[tool_call]), completion(content='Não consegui consultar.')])
    asyncio.run(agent.run('Consulta'))
    assert json.loads(requests[1]['messages'][-1]['content'])['ok'] is False
    read.assert_not_awaited()
    write.assert_not_awaited()


def test_tool_failure_is_reported_without_private_details():
    agent, requests, read, _ = build_agent([completion(calls=[call()]), completion(content='Consulta indisponível.')])
    read.side_effect = RuntimeError('private-password')
    asyncio.run(agent.run('Consulta'))
    assert 'private-password' not in json.dumps(requests)
    assert json.loads(requests[1]['messages'][-1]['content'])['ok'] is False


def test_round_budget_prevents_infinite_loop():
    agent, requests, read, _ = build_agent([completion(calls=[call()])], max_rounds=1)
    with pytest.raises(PlannerError, match='limit'):
        asyncio.run(agent.run('Consulta'))
    assert len(requests) == 1


@pytest.mark.parametrize('status', [301, 400, 401, 403, 429, 500])
def test_http_errors_do_not_expose_response_body(status):
    client = SkynetClient(SkynetSettings(api_key='fake-test-key'), transport=
                          httpx.MockTransport(lambda r: httpx.Response(status, text='private-password')))
    with pytest.raises(PlannerError) as error:
        asyncio.run(client.complete([], []))
    assert 'private-password' not in str(error.value)


@pytest.mark.parametrize('body', [{}, {'choices': []}, completion(content='partial', reason='length'),
                                  completion(), completion(calls=[call()], reason='stop'),
                                  completion(content='text', reason='tool_calls')])
def test_invalid_or_truncated_responses_rejected(body):
    client = SkynetClient(SkynetSettings(api_key='fake-test-key'), transport=
                          httpx.MockTransport(lambda r: httpx.Response(200, json=body)))
    with pytest.raises(PlannerError):
        asyncio.run(client.complete([], []))


def test_previous_messages_reach_model_in_order():
    agent, requests, _, _ = build_agent([completion(content='A rede terá 10 UEs.')])
    history = [HistoryMessage(role='user', content='Quero uma rede 5G.'),
               HistoryMessage(role='assistant', content='Quantos UEs?')]
    asyncio.run(agent.run('10', history=history))
    assert requests[0]['messages'][1:] == [
        {'role':'user','content':'Quero uma rede 5G.'},
        {'role':'assistant','content':'Quantos UEs?'}, {'role':'user','content':'10'}]
    assert len(history) == 2


def test_history_cannot_supply_system_instructions():
    agent, requests, _, _ = build_agent([])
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
