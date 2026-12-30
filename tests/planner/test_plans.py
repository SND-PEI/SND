"""Requests that end in a NetworkSpec, a question or an error."""
import asyncio
import json

import httpx
import pytest
from pydantic import ValidationError

from shared.models.network_spec import NetworkSpec
from shared.models.planner_history import HistoryMessage
from tests.planner.helpers import build_planner, call, completion, final, proposal
from worker.planner.client import PlannerError, SkynetClient, SkynetSettings
from worker.planner.debug import save_invalid_response
from worker.planner.results import ClarificationRequest, PlanProposal, RESULT_ADAPTER


def test_four_existing_scenarios_validate_after_real_tool_protocol():
    filename = 's4.json'
    agent, requests, read, write = build_planner([completion(calls=[call()]), final(proposal(filename))])
    result = asyncio.run(agent.plan('Plan the network with the given requirements.'))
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
    agent, requests, _, _ = build_planner([completion(calls=[call()]), final(bad), final(proposal())])
    result = asyncio.run(agent.plan('5G network'))
    assert isinstance(result, PlanProposal)
    feedback = json.loads(requests[2]['messages'][-1]['content'])['validation_errors']
    locations = [item['loc'] for item in feedback]
    assert ['proposal','network_spec','core','vm_id'] in locations
    assert ['proposal','network_spec','ue_groups',0,'dnn_names',0] in locations
    assert all('input' not in error and 'ctx' not in error for error in feedback)


def test_tool_failure_cannot_produce_proposal():
    # The first measurement works, the second fails: the old one must not be used.
    agent, _, read, _ = build_planner([completion(calls=[call()]), completion(calls=[call('call-2')]), final(proposal())],
                                      max_corrections=0)
    read.side_effect = [read.return_value, RuntimeError('private')]
    with pytest.raises(PlannerError, match='correction limit'):
        asyncio.run(agent.plan('Network'))


def test_correction_budget_and_round_budget_are_bounded():
    agent, requests, _, _ = build_planner([completion(content='invalid')]*3, max_corrections=2)
    with pytest.raises(PlannerError, match='correction limit'):
        asyncio.run(agent.plan('Network'))
    assert len(requests) == 3
    agent, requests, _, _ = build_planner([completion(content='invalid')], max_rounds=1)
    with pytest.raises(PlannerError, match='conversation limit'):
        asyncio.run(agent.plan('Network'))
    assert len(requests) == 1


def test_clarification_uses_history_without_inventing_spec():
    questions = {'status':'clarification','questions':['Qual o PLMN e TAC?']}
    agent, requests, read, _ = build_planner([final(questions)])
    history = [HistoryMessage(role='user',content='I want 10 UEs.'),
               HistoryMessage(role='assistant',content='How many slices?')]
    result = asyncio.run(agent.plan('Two', history=history))
    assert isinstance(result, ClarificationRequest)
    assert not hasattr(result,'network_spec')
    assert requests[0]['messages'][1]['content'] == 'I want 10 UEs.'
    read.assert_not_awaited()


def test_debug_writes_only_invalid_final_content_and_redacts_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv('SKYNET_API_KEY', 'fake-secret-key')
    agent, _, _, _ = build_planner([completion(content='bad JSON fake-secret-key')],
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
    agent, requests, read, _ = build_planner([completion(calls=[call()]), completion(content=truncated), final(proposal())])
    assert isinstance(asyncio.run(agent.plan('5G network with 2 UEs')), PlanProposal)
    assert 'tools' in requests[0] and 'response_format' not in requests[0]
    correction = requests[2]
    assert 'tools' not in correction and 'tool_choice' not in correction
    assert correction['response_format']['type'] == 'json_schema'
    assert correction['response_format']['json_schema']['schema'] == RESULT_ADAPTER.json_schema()
    # The tool results stay in the history the correction sees.
    assert any(message['role'] == 'tool' for message in correction['messages'])
    read.assert_awaited_once()


def spec():
    return proposal('s2.json')['network_spec']


def test_total_limit_across_groups():
    data = spec()
    data['dnns'][0]['subnet'] = '10.0.0.0/16'
    data['ue_groups'][0]['count'] = 512
    data['ue_groups'].append({**data['ue_groups'][0], 'id': 'second', 'count': 512})
    NetworkSpec.model_validate(data)
    data['ue_groups'].append({**data['ue_groups'][0], 'id': 'third', 'count': 1})
    with pytest.raises(ValidationError, match='1024'):
        NetworkSpec.model_validate(data)


def test_dnn_capacity_counts_all_groups():
    subnet = '192.168.100.0/30'
    room = 1
    data = spec()
    data['dnns'][0]['subnet'] = subnet
    data['ue_groups'][0]['count'] = room
    NetworkSpec.model_validate(data)
    data['ue_groups'].append({**data['ue_groups'][0], 'id':'second', 'count':1})
    with pytest.raises(ValidationError, match=f'room for {room}'):
        NetworkSpec.model_validate(data)


def test_debug_redacts_tokens_and_keys_without_corrupting_numbers(tmp_path, monkeypatch):
    monkeypatch.setenv('SOME_KEY_OPTION','1')
    tmp_path.chmod(0o755)
    body = 'revision: 1 PVEAPIToken=user@realm!id=unknown-secret\n"token": "not-in-env"\n-----BEGIN PRIVATE KEY-----\nprivate-material\n-----END PRIVATE KEY-----'
    output = save_invalid_response(body,tmp_path).read_text()
    assert 'revision: 1' in output
    for secret in ['unknown-secret','not-in-env','private-material']:
        assert secret not in output
    assert tmp_path.stat().st_mode & 0o777 == 0o700


@pytest.mark.parametrize('failure', [502,503,429,'timeout'])
def test_transient_http_failure_retries_same_request(failure):
    calls=[]
    def handler(request):
        calls.append(request.content)
        if len(calls)==1:
            if failure=='timeout': raise httpx.ReadTimeout('secret',request=request)
            return httpx.Response(failure)
        return httpx.Response(200,json=completion(content='ok'))
    client=SkynetClient(SkynetSettings(api_key='fake',retry_delay_seconds=0),transport=httpx.MockTransport(handler))
    assert asyncio.run(client.complete([{'role':'user','content':'test'}],[])).content=='ok'
    assert calls[0]==calls[1]


def test_unused_vm_rejected_before_proposal():
    from worker.planner.results import parse_result
    candidate=proposal()
    candidate['network_spec']['virtual_machines'].append({**candidate['network_spec']['virtual_machines'][0],'id':'second'})
    with pytest.raises(ValidationError,match='Nothing runs on VM'):
        parse_result(json.dumps(candidate))
