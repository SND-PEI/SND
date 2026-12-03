import asyncio
import json
from unittest.mock import AsyncMock

import httpx
import pytest
from pydantic import BaseModel, ConfigDict

from shared.models.plugin import PluginMetadata
from worker.planner.agent import PlannerAgent
from worker.planner.client import PlannerError, SkynetClient, SkynetSettings
from worker.planner.plugins import InMemoryPluginRepository, PluginRegistry, PluginTool


class Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid")


def completion(*, calls=None, content=None, reason=None):
    return {"choices": [{"finish_reason": reason or ("tool_calls" if calls else "stop"),
                         "message": {"role": "assistant", "content": content,
                                     "reasoning_content": "internal text",
                                     **({"tool_calls": calls} if calls else {})}}]}


def call(id="call-1", name="proxmox__get_resources", arguments="{}"):
    return {"id": id, "type": "function", "function": {"name": name, "arguments": arguments}}


def build(responses, **limits):
    requests = []
    read = AsyncMock(return_value={"cpu_logical_count": 32})
    write = AsyncMock()

    class Plugin:
        plugin_id = "proxmox"
        version = "1.0.0"

        def get_tools(self):
            return [PluginTool("get_resources", "Resources", Arguments, read, True),
                    PluginTool("delete_vm", "Write", Arguments, write, False)]

    def handler(request):
        assert request.headers['authorization'] == 'Bearer fake-test-key'
        requests.append(json.loads(request.content))
        return httpx.Response(200, json=responses[len(requests)-1])

    registry = PluginRegistry(InMemoryPluginRepository([PluginMetadata(
        plugin_id='proxmox', name='Proxmox', description='Resources', version='1.0.0', enabled=True
    )]), {'proxmox': lambda metadata: Plugin()})
    asyncio.run(registry.load())
    client = SkynetClient(SkynetSettings(api_key='fake-test-key'), transport=httpx.MockTransport(handler))
    return PlannerAgent(client, registry, **limits), requests, read, write


def test_complete_tool_loop_and_followup_protocol():
    agent, requests, read, write = build([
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
    agent, requests, read, write = build([completion(calls=[tool_call]), completion(content='Não consegui consultar.')])
    asyncio.run(agent.run('Consulta'))
    assert json.loads(requests[1]['messages'][-1]['content'])['ok'] is False
    read.assert_not_awaited()
    write.assert_not_awaited()


def test_tool_failure_is_reported_without_private_details():
    agent, requests, read, _ = build([completion(calls=[call()]), completion(content='Consulta indisponível.')])
    read.side_effect = RuntimeError('private-password')
    asyncio.run(agent.run('Consulta'))
    assert 'private-password' not in json.dumps(requests)
    assert json.loads(requests[1]['messages'][-1]['content'])['ok'] is False


def test_multiple_calls_get_matching_results_in_order():
    agent, requests, read, _ = build([
        completion(calls=[call('a'), call('b')]), completion(content='Concluído.')])
    asyncio.run(agent.run('Consulta'))
    assert read.await_count == 2
    assert [m['tool_call_id'] for m in requests[1]['messages'] if m['role'] == 'tool'] == ['a', 'b']


def test_repeated_tool_ids_rejected_before_second_execution():
    agent, _, read, _ = build([completion(calls=[call()]), completion(calls=[call()])])
    with pytest.raises(PlannerError, match='duplicate'):
        asyncio.run(agent.run('Consulta'))
    assert read.await_count == 1


def test_tool_budget_rejects_whole_batch():
    agent, _, read, _ = build([completion(calls=[call('a'), call('b')])], max_tool_calls=1)
    with pytest.raises(PlannerError, match='limit'):
        asyncio.run(agent.run('Consulta'))
    read.assert_not_awaited()


def test_round_budget_prevents_infinite_loop():
    agent, requests, read, _ = build([completion(calls=[call()])], max_rounds=1)
    with pytest.raises(PlannerError, match='limit'):
        asyncio.run(agent.run('Consulta'))
    assert len(requests) == 1


def test_direct_clarification_and_no_shared_conversation():
    agent, requests, read, _ = build([completion(content='Quantos UEs?'), completion(content='Qual o DNN?')])
    assert asyncio.run(agent.run('Quero uma rede')) == 'Quantos UEs?'
    assert asyncio.run(agent.run('Outro pedido')) == 'Qual o DNN?'
    assert len(requests[1]['messages']) == 2
    read.assert_not_awaited()


def test_empty_request_does_not_call_api():
    agent, requests, _, _ = build([])
    with pytest.raises(PlannerError):
        asyncio.run(agent.run('  '))
    assert requests == []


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


@pytest.mark.parametrize('error_type', [httpx.ConnectError, httpx.ReadTimeout])
def test_connection_errors_are_sanitized(error_type):
    def handle(request):
        raise error_type('private-password', request=request)
    client = SkynetClient(SkynetSettings(api_key='fake-test-key'), transport=httpx.MockTransport(handle))
    with pytest.raises(PlannerError) as error:
        asyncio.run(client.complete([], []))
    assert 'private-password' not in str(error.value)


def test_env_settings(monkeypatch):
    monkeypatch.setenv('SKYNET_API_KEY', 'fake-test-key')
    monkeypatch.setenv('PLANNER_MODEL', 'qwen3.8-27b')
    assert SkynetSettings.from_env().model == 'qwen3.8-27b'
    monkeypatch.delenv('SKYNET_API_KEY')
    with pytest.raises(PlannerError):
        SkynetSettings.from_env()
