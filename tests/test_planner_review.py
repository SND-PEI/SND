"""Regression tests for deployment constraints and safe Planner recovery."""
import asyncio
import json

import httpx
import pytest
from pydantic import ValidationError

from shared.models.network_spec import NetworkSpec
from worker.planner.client import SkynetClient, SkynetSettings
from worker.planner.debug import save_invalid_response
from test_planner_plans import build, call, completion, final, proposal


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
    agent, _, _, _=build([completion(calls=[call()]),final(three_vm_proposal())])
    result=asyncio.run(agent.plan('Separa core, gNB e UEs em 3 VMs'))
    assert vm_count(result.network_spec)==3
