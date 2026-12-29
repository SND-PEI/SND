import asyncio
import json
from copy import deepcopy
from pathlib import Path
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from shared.models.planner_history import HistoryMessage
from worker.planner.client import PlannerError
from worker.planner.conversation import PlannerConversation
from worker.planner.results import PlanProposal, ClarificationRequest, RESULT_ADAPTER
from test_planner_agent import build as build_agent, call, completion


OBSERVATION = {
    "node": "flux-node5", "observed_at": "2026-11-21T20:00:15Z",
    "cpu_logical_count": 32, "cpu_usage_percent": 2.0,
    "memory_total_mib": 354562.0, "memory_used_mib": 24910.0,
    "memory_free_mib": None, "memory_available_mib": 329652.0,
    "uptime_seconds": 123,
    "storage": {"name": "performance", "type": "lvm", "active": True,
                "enabled": True, "shared": True, "total_gib": 8192.0,
                "used_gib": 6394.0, "available_gib": 1798.0},
}


def build(responses, **limits):
    agent, requests, read, write = build_agent(responses, **limits)
    read.return_value = deepcopy(OBSERVATION)
    return agent, requests, read, write

SCENARIOS = Path(__file__).resolve().parents[1] / 'shared/examples/scenarios'


def proposal(name='s1.json'):
    return {'status': 'proposal', 'summary': 'Proposta para revisão do utilizador.',
            'assumptions': ['Dimensionamento proposto, sem reserva de recursos.'],
            'network_spec': json.loads((SCENARIOS / name).read_text())}


def final(data):
    return completion(content=json.dumps(data))


@pytest.mark.parametrize('filename', ['s1.json','s2.json','s3.json','s4.json'])
def test_four_existing_scenarios_validate_after_real_tool_protocol(filename):
    agent, requests, read, write = build([completion(calls=[call()]), final(proposal(filename))])
    result = asyncio.run(agent.plan('Planeia a rede com os requisitos indicados.'))
    assert isinstance(result, PlanProposal)
    assert result.network_spec.model_dump(mode='json')['plmn'] == {'mcc': '001', 'mnc': '01'}
    assert result.network_spec.dnns[0].subnet.version == 4
    assert result.status == 'proposal'
    read.assert_awaited_once()
    write.assert_not_awaited()
    assert 'NetworkSpec' in requests[0]['messages'][0]['content']
    assert 'additionalProperties' in requests[0]['messages'][0]['content']


def test_invalid_networkspec_is_corrected_with_field_locations():
    bad = proposal()
    bad['network_spec']['core']['vm_id'] = 'missing-vm'
    bad['network_spec']['ue_groups'][0]['dnn_names'] = ['missing-dnn']
    agent, requests, _, _ = build([completion(calls=[call()]), final(bad), final(proposal())])
    result = asyncio.run(agent.plan('Rede 5G'))
    assert isinstance(result, PlanProposal)
    feedback = json.loads(requests[2]['messages'][-1]['content'])['validation_errors']
    locations = [item['loc'] for item in feedback]
    assert ['proposal','network_spec','core','vm_id'] in locations
    assert ['proposal','network_spec','ue_groups',0,'dnn_names',0] in locations
    assert all('input' not in error and 'ctx' not in error for error in feedback)


def test_tool_failure_cannot_produce_proposal():
    agent, _, read, _ = build([completion(calls=[call()]), final(proposal())], max_corrections=0)
    read.side_effect = RuntimeError('private')
    with pytest.raises(PlannerError, match='correction limit'):
        asyncio.run(agent.plan('Rede'))


def test_correction_budget_and_round_budget_are_bounded():
    agent, requests, _, _ = build([completion(content='invalid')]*3, max_corrections=2)
    with pytest.raises(PlannerError, match='correction limit'):
        asyncio.run(agent.plan('Rede'))
    assert len(requests) == 3
    agent, requests, _, _ = build([completion(content='invalid')], max_rounds=1)
    with pytest.raises(PlannerError, match='conversation limit'):
        asyncio.run(agent.plan('Rede'))
    assert len(requests) == 1


def test_clarification_uses_history_without_inventing_spec():
    questions = {'status':'clarification','questions':['Qual o PLMN e TAC?']}
    agent, requests, read, _ = build([final(questions)])
    history = [HistoryMessage(role='user',content='Quero 10 UEs.'),
               HistoryMessage(role='assistant',content='Quantas slices?')]
    result = asyncio.run(agent.plan('Duas', history=history))
    assert isinstance(result, ClarificationRequest)
    assert not hasattr(result,'network_spec')
    assert requests[0]['messages'][1]['content'] == 'Quero 10 UEs.'
    read.assert_not_awaited()


def test_invalid_result_never_saved_to_history():
    repo = AsyncMock()
    repo.load.return_value = []
    agent, _, _, _ = build([completion(content='not json')], max_corrections=0)
    with pytest.raises(PlannerError):
        asyncio.run(PlannerConversation(agent, repo).run(uuid4(),'Rede',uuid4(),planning=True))
    repo.append_turn.assert_not_awaited()


def test_explicit_nondefault_values_survive_plan_and_conversation_storage():
    candidate = proposal('s2.json')
    spec = candidate['network_spec']
    spec['plmn'] = {'mcc':'999', 'mnc':'99'}
    spec['tac'] = 42
    spec['dnns'][0]['subnet'] = '172.20.0.0/24'
    spec['dnns'][0]['nat'] = False
    candidate['assumptions'] = ['Distribuição e dimensionamento das VMs propostos.']
    agent, requests, _, _ = build([completion(calls=[call()]), final(candidate)])
    repo = AsyncMock()
    repo.load.return_value = []
    request = ('Quero 10 UEs, PLMN 999/99, TAC 42, DNN internet em 172.20.0.0/24 sem NAT. '
               'Escolhe os restantes dados e as VMs.')
    reply = asyncio.run(PlannerConversation(agent,repo).run(uuid4(),request,uuid4(),planning=True))
    saved = json.loads(repo.append_turn.await_args.args[3])['network_spec']
    assert saved['plmn'] == spec['plmn']
    assert saved['tac'] == 42
    assert saved['dnns'][0]['subnet'] == '172.20.0.0/24'
    assert saved['dnns'][0]['nat'] is False
    assert requests[0]['messages'][-1]['content'] == request


def test_debug_writes_only_invalid_final_content_and_redacts_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv('SKYNET_API_KEY', 'fake-secret-key')
    agent, _, _, _ = build([completion(content='bad JSON fake-secret-key')],
                           max_corrections=0, debug_dir=tmp_path)
    with pytest.raises(PlannerError) as exc:
        asyncio.run(agent.plan('PRIVATE USER REQUEST'))
    files = list(tmp_path.glob('*.txt'))
    assert len(files) == 1
    assert files[0].read_text() == 'bad JSON [REDACTED]'
    assert files[0].stat().st_mode & 0o777 == 0o600
    assert str(files[0]) in str(exc.value)
    assert 'fake-secret-key' not in str(exc.value)
    assert 'PRIVATE USER REQUEST' not in files[0].read_text()


def test_truncated_json_is_corrected_with_server_schema_and_without_tools():
    # Seen live on Skynet: the final "}" missing from a long proposal.
    truncated = json.dumps(proposal())[:-1]
    agent, requests, read, _ = build([completion(calls=[call()]), completion(content=truncated), final(proposal())])
    assert isinstance(asyncio.run(agent.plan('Rede 5G com 2 UEs')), PlanProposal)
    assert 'tools' in requests[0] and 'response_format' not in requests[0]
    correction = requests[2]
    assert 'tools' not in correction and 'tool_choice' not in correction
    assert correction['response_format']['type'] == 'json_schema'
    assert correction['response_format']['json_schema']['schema'] == RESULT_ADAPTER.json_schema()
    # The tool results stay in the history the correction sees.
    assert any(message['role'] == 'tool' for message in correction['messages'])
    read.assert_awaited_once()
