"""Requests that end in a NetworkSpec, a question or an error."""
import asyncio
import json
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from pydantic import ValidationError

from shared.models.network_spec import NetworkSpec
from shared.models.planner_history import HistoryMessage
from tests.planner.helpers import build_planner, call, completion, final, proposal
from worker.planner.client import PlannerError, SkynetClient, SkynetSettings
from worker.planner.conversation import PlannerConversation
from worker.planner.debug import save_invalid_response
from worker.planner.results import ClarificationRequest, PlanProposal, RESULT_ADAPTER


@pytest.mark.parametrize('filename', ['s1.json','s2.json','s3.json','s4.json'])
def test_four_existing_scenarios_validate_after_real_tool_protocol(filename):
    agent, requests, read, write = build_planner([completion(calls=[call()]), final(proposal(filename))])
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
    agent, requests, _, _ = build_planner([completion(calls=[call()]), final(bad), final(proposal())])
    result = asyncio.run(agent.plan('Rede 5G'))
    assert isinstance(result, PlanProposal)
    feedback = json.loads(requests[2]['messages'][-1]['content'])['validation_errors']
    locations = [item['loc'] for item in feedback]
    assert ['proposal','network_spec','core','vm_id'] in locations
    assert ['proposal','network_spec','ue_groups',0,'dnn_names',0] in locations
    assert all('input' not in error and 'ctx' not in error for error in feedback)


def test_tool_failure_cannot_produce_proposal():
    agent, _, read, _ = build_planner([completion(calls=[call()]), final(proposal())], max_corrections=0)
    read.side_effect = RuntimeError('private')
    with pytest.raises(PlannerError, match='correction limit'):
        asyncio.run(agent.plan('Rede'))


def test_correction_budget_and_round_budget_are_bounded():
    agent, requests, _, _ = build_planner([completion(content='invalid')]*3, max_corrections=2)
    with pytest.raises(PlannerError, match='correction limit'):
        asyncio.run(agent.plan('Rede'))
    assert len(requests) == 3
    agent, requests, _, _ = build_planner([completion(content='invalid')], max_rounds=1)
    with pytest.raises(PlannerError, match='conversation limit'):
        asyncio.run(agent.plan('Rede'))
    assert len(requests) == 1


def test_clarification_uses_history_without_inventing_spec():
    questions = {'status':'clarification','questions':['Qual o PLMN e TAC?']}
    agent, requests, read, _ = build_planner([final(questions)])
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
    agent, _, _, _ = build_planner([completion(content='not json')], max_corrections=0)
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
    agent, requests, _, _ = build_planner([completion(calls=[call()]), final(candidate)])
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
    assert isinstance(asyncio.run(agent.plan('Rede 5G com 2 UEs')), PlanProposal)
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
    data['ue_groups'][1]['count'] = 513
    with pytest.raises(ValidationError, match='1024'):
        NetworkSpec.model_validate(data)


@pytest.mark.parametrize('subnet,room', [('192.168.100.0/30',1), ('192.168.100.0/29',5)])
def test_dnn_capacity_counts_all_groups(subnet, room):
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


def three_vm_proposal():
    candidate=proposal()
    net=candidate['network_spec']
    template=net['virtual_machines'][0]
    net['virtual_machines']=[{**template,'id':f'{role}-vm','name':f'snd-{role}'} for role in ('core','gnb','ue')]
    net['core']['vm_id']='core-vm'
    net['gnbs'][0]['vm_id']='gnb-vm'
    for group in net['ue_groups']:
        group['vm_id']='ue-vm'
    return candidate


def test_two_vms_rejected_before_proposal():
    from worker.planner.results import parse_result
    candidate=proposal()
    net=candidate['network_spec']
    net['virtual_machines'].append({**net['virtual_machines'][0],'id':'second'})
    net['ue_groups'][0]['vm_id']='second'
    with pytest.raises(ValidationError,match='three different VMs'):
        parse_result(json.dumps(candidate))


def test_unused_vm_rejected_before_proposal():
    from worker.planner.results import parse_result
    candidate=proposal()
    candidate['network_spec']['virtual_machines'].append({**candidate['network_spec']['virtual_machines'][0],'id':'second'})
    with pytest.raises(ValidationError,match='Nothing runs on VM'):
        parse_result(json.dumps(candidate))


def test_ue_groups_split_over_vms_rejected():
    from worker.planner.results import parse_result
    candidate=three_vm_proposal()
    net=candidate['network_spec']
    net['ue_groups'].append({**net['ue_groups'][0],'id':'more','vm_id':'gnb-vm'})
    with pytest.raises(ValidationError,match='three different VMs'):
        parse_result(json.dumps(candidate))


def test_three_vm_proposal_survives_agent_and_reaches_deployer_layout():
    from worker.config_generator.render import vm_count
    agent, _, _, _=build_planner([completion(calls=[call()]),final(three_vm_proposal())])
    result=asyncio.run(agent.plan('Separa core, gNB e UEs em 3 VMs'))
    assert vm_count(result.network_spec)==3
