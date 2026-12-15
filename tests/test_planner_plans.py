import asyncio
import json
from copy import deepcopy
from pathlib import Path
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pydantic import ValidationError

from shared.models.planner_history import HistoryMessage
from worker.planner.client import PlannerError
from worker.planner.conversation import PlannerConversation
from worker.planner.results import PlanProposal, ClarificationRequest, PlanningBlocked, RESULT_ADAPTER, parse_result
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


def test_bad_json_is_corrected_without_returning_invalid_plan():
    agent, requests, _, _ = build([completion(calls=[call()]), completion(content='```json\n{}\n```'),
                                 final(proposal())])
    assert isinstance(asyncio.run(agent.plan('Rede')), PlanProposal)
    assert 'validation_errors' in requests[2]['messages'][-1]['content']


def test_plain_text_in_plan_mode_is_not_treated_as_valid_result():
    agent, _, _, _ = build([completion(content='Tudo certo!')], max_corrections=0)
    with pytest.raises(PlannerError, match='correction limit'):
        asyncio.run(agent.plan('Rede'))


def test_no_tool_call_cannot_produce_proposal():
    agent, requests, read, _ = build([final(proposal()), completion(calls=[call()]), final(proposal())])
    result = asyncio.run(agent.plan('Rede'))
    assert isinstance(result, PlanProposal)
    feedback = json.loads(requests[1]['messages'][-1]['content'])
    assert feedback['validation_errors'][0]['missing_tools'] == ['proxmox__get_resources']
    read.assert_awaited_once()


def test_tool_failure_cannot_produce_proposal():
    agent, _, read, _ = build([completion(calls=[call()]), final(proposal())], max_corrections=0)
    read.side_effect = RuntimeError('private')
    with pytest.raises(PlannerError, match='correction limit'):
        asyncio.run(agent.plan('Rede'))


def test_rag_when_available_must_be_consulted():
    agent, requests, _, _ = build([completion(calls=[call()]), final(proposal()),
        final({'status':'blocked','reason':'Documentação indisponível.'})])
    original = agent.registry.list_tools
    agent.registry.list_tools = lambda: original() + [{
        'name':'rag__search','description':'Docs','input_schema':{'type':'object'},'read_only':True}]
    result = asyncio.run(agent.plan('Rede'))
    assert isinstance(result, PlanningBlocked)
    feedback = json.loads(requests[2]['messages'][-1]['content'])
    assert feedback['validation_errors'][0]['missing_tools'] == ['rag__search']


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


@pytest.mark.parametrize('payload', [
    '{"status":"blocked","status":"clarification","questions":["Qual PLMN?"]}',
    '{"status":"blocked","reason":"Indisponível","extra":NaN}',
    json.dumps({'status':'clarification','questions':[]}),
    json.dumps({'status':'clarification','questions':['  ']}),
    json.dumps({**proposal(), 'approved':True}),
])
def test_invalid_envelopes_rejected(payload):
    with pytest.raises(ValueError):
        parse_result(payload)


def test_numeric_strings_and_extra_spec_fields_rejected():
    candidate = proposal()
    candidate['network_spec']['virtual_machines'][0]['memory_mib'] = '4096'
    with pytest.raises(ValidationError):
        parse_result(json.dumps(candidate))
    candidate = proposal()
    candidate['network_spec']['unknown'] = 'not part of contract'
    with pytest.raises(ValidationError):
        parse_result(json.dumps(candidate))


def test_conversation_saves_only_validated_json_and_returns_typed_result():
    repo = AsyncMock()
    repo.load.return_value = []
    agent, _, _, _ = build([completion(calls=[call()]), final(proposal())])
    user, conversation = uuid4(), uuid4()
    reply = asyncio.run(PlannerConversation(agent, repo).run(user, 'Rede', conversation, planning=True))
    assert isinstance(reply.result, PlanProposal)
    stored = repo.append_turn.await_args.args[3]
    assert json.loads(stored)['status'] == 'proposal'
    assert json.loads(stored)['network_spec']['schema_version'] == '3.0'


def test_invalid_result_never_saved_to_history():
    repo = AsyncMock()
    repo.load.return_value = []
    agent, _, _, _ = build([completion(content='not json')], max_corrections=0)
    with pytest.raises(PlannerError):
        asyncio.run(PlannerConversation(agent, repo).run(uuid4(),'Rede',uuid4(),planning=True))
    repo.append_turn.assert_not_awaited()


def test_cli_chat_preserves_structured_clarification(monkeypatch, capsys):
    from worker.planner import __main__ as cli
    from unittest.mock import Mock
    agent = AsyncMock()
    observed = []
    async def plan(request, *, history):
        observed.append((request, list(history)))
        return ClarificationRequest(status='clarification', questions=['Qual o PLMN?'])
    agent.plan.side_effect = plan
    registry = Mock()
    registry.load = AsyncMock()
    monkeypatch.setattr(cli,'create_registry',lambda repo:registry)
    monkeypatch.setattr(cli,'PlannerAgent',lambda *args:agent)
    monkeypatch.setattr(cli.SkynetSettings,'from_env',lambda:Mock())
    entries = iter(['Quero 10 UEs','001/01','/sair'])
    monkeypatch.setattr('builtins.input',lambda prompt:next(entries))
    asyncio.run(cli.run(None,True,chat=True,planning=True))
    assert json.loads(observed[1][1][-1].content)['status'] == 'clarification'
    assert observed[1][0] == '001/01'
    agent.run.assert_not_awaited()


def test_proposal_with_both_plugins_uses_results_before_final_validation():
    from pydantic import BaseModel, ConfigDict
    from worker.planner.plugins import PluginRegistry, InMemoryPluginRepository, PluginTool
    from shared.models.plugin import PluginMetadata
    class NoArgs(BaseModel):
        model_config = ConfigDict(extra='forbid')
    class ExamplePlugin:
        version = '1'
        def __init__(self, metadata): self.plugin_id = metadata.plugin_id
        async def read(self, args):
            return deepcopy(OBSERVATION) if self.plugin_id == 'proxmox' else {'sections':[{'source':'docs'}]}
        def get_tools(self):
            name = 'get_resources' if self.plugin_id == 'proxmox' else 'search'
            return [PluginTool(name, 'Read', NoArgs, self.read, True)]
    registry = PluginRegistry(InMemoryPluginRepository([
        PluginMetadata(plugin_id=name,name=name,description=name,version='1',enabled=True)
        for name in ['proxmox','rag']
    ]),{'proxmox':ExamplePlugin,'rag':ExamplePlugin})
    asyncio.run(registry.load())
    agent, requests, _, _ = build([
        completion(calls=[call('resources'),call('docs', name='rag__search')]), final(proposal())])
    agent.registry = registry
    result = asyncio.run(agent.plan('Rede'))
    assert isinstance(result,PlanProposal)
    assert [m['tool_call_id'] for m in requests[1]['messages'] if m['role']=='tool'] == ['resources','docs']


def test_sparse_request_can_return_complete_plan_with_assumptions():
    candidate = proposal('s2.json')
    candidate['assumptions'] = [
        'PLMN 001/01 e TAC 1 propostos para laboratório.',
        'Slice eMBB SST 1 sem SD; DNN internet com NAT e subnet privada propostos.',
        'Distribuição e tamanhos de VMs propostos sem reserva de capacidade.',
    ]
    agent, requests, _, _ = build([completion(calls=[call()]), final(candidate)])
    result = asyncio.run(agent.plan('Quero uma rede 5G com 10 UEs'))
    assert isinstance(result, PlanProposal)
    assert sum(group.count for group in result.network_spec.ue_groups) == 10
    assert result.assumptions == candidate['assumptions']
    # O prompt com a política é entregue também após as tools, não só no primeiro pedido.
    for request in requests:
        assert 'POLÍTICA DE PREENCHIMENTO AUTÓNOMO' in request['messages'][0]['content']
    assert len(requests) == 2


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


def test_explicit_incompatible_requirement_can_still_request_clarification():
    agent, _, read, _ = build([final({'status':'clarification', 'questions':[
        'O MVP suporta até 3 VMs. Aceitas distribuir os serviços por 3 em vez das 4 pedidas?'
    ]})])
    result = asyncio.run(agent.plan('Quero exatamente 4 VMs.'))
    assert isinstance(result, ClarificationRequest)
    assert len(result.questions) == 1
    read.assert_not_awaited()


def test_observations_are_attached_by_python_and_saved_without_llm_rewriting():
    repo = AsyncMock()
    repo.load.return_value = []
    agent, requests, _, _ = build([completion(calls=[call()]), final(proposal())])
    reply = asyncio.run(PlannerConversation(agent, repo).run(
        uuid4(), '10 UEs', uuid4(), planning=True))
    saved = json.loads(repo.append_turn.await_args.args[3])
    assert saved['observed_resources'] == OBSERVATION
    assert reply.result.observed_resources.memory_total_mib == 354562.0
    assert reply.result.observed_resources.memory_available_mib == 329652.0
    assert reply.result.observed_resources.memory_free_mib is None
    from worker.planner.results import RESULT_ADAPTER
    assert 'observed_resources' not in json.dumps(RESULT_ADAPTER.json_schema())


def test_model_cannot_supply_its_own_observations():
    fake = {**proposal(), 'observed_resources': OBSERVATION}
    with pytest.raises(ValidationError):
        parse_result(json.dumps(fake))


def test_incomplete_resource_result_cannot_authorize_proposal():
    agent, _, read, _ = build([completion(calls=[call()]), final(proposal())], max_corrections=0)
    read.return_value = {'cpu_logical_count': 32}
    with pytest.raises(PlannerError, match='correction limit'):
        asyncio.run(agent.plan('10 UEs'))


def test_observation_is_not_reused_in_next_turn():
    agent, _, _, _ = build([completion(calls=[call()]), final(proposal()),
                            final(proposal())], max_corrections=0)
    asyncio.run(agent.plan('10 UEs'))
    with pytest.raises(PlannerError, match='correction limit'):
        asyncio.run(agent.plan('20 UEs'))


def test_failed_refresh_invalidates_previous_observation():
    agent, _, read, _ = build([
        completion(calls=[call('first')]), completion(calls=[call('refresh')]),
        final(proposal())], max_corrections=0)
    read.side_effect = [deepcopy(OBSERVATION), RuntimeError('offline')]
    with pytest.raises(PlannerError, match='correction limit'):
        asyncio.run(agent.plan('10 UEs'))


def test_software_versions_are_documentary_not_deployment_pins():
    agent, _, _, _ = build([completion(calls=[call()]), final(proposal())])
    result = asyncio.run(agent.plan('10 UEs'))
    versions = result.model_dump(mode='json')['software_versions']
    assert versions['status'] == 'deployment_versions_pending'
    assert {r['software']: r['documentation_version'] for r in versions['references']} == {
        'open5gs': '2.8.0', 'ueransim': '3.3.0', 'mongodb': '8.0'}
    assert all(r['deployment_version'] is None for r in versions['references'])
    for ref in versions['references']:
        assert (SCENARIOS.parents[2] / ref['source']).is_file()
    with pytest.raises(ValidationError):
        parse_result(json.dumps({**proposal(), 'software_versions': versions}))


def test_vm_units_are_binary_and_do_not_add_fields_to_networkspec():
    vm = parse_result(json.dumps(proposal())).network_spec.virtual_machines[0]
    assert vm.memory_mib == 4096
    assert vm.memory_bytes == 4_294_967_296
    assert vm.memory_bytes / 2**20 == 4096
    assert vm.disk_bytes == vm.disk_mib * 2**20
    assert vm.disk_bytes / 2**30 == 40.5
    assert 'memory_bytes' not in vm.model_dump()
    assert 'disk_bytes' not in vm.model_dump()
    schema = vm.model_json_schema()['properties']
    assert 'MiB' in schema['memory_mib']['description']
    assert 'MiB' in schema['disk_mib']['description']


def test_correction_failure_identifies_field_and_type_without_echoing_values():
    candidate = proposal()
    candidate['network_spec']['virtual_machines'][0]['memory_mib'] = 'private-value'
    agent, _, _, _ = build([final(candidate)], max_corrections=0)
    with pytest.raises(PlannerError) as exc:
        asyncio.run(agent.plan('Rede'))
    message = str(exc.value)
    assert 'network_spec.virtual_machines.0.memory_mib: int_type' in message
    assert 'private-value' not in message


def test_diagnostic_hides_unknown_field_names_and_values():
    candidate = {**proposal(), 'private-key-name': 'private-value'}
    agent, _, _, _ = build([final(candidate)], max_corrections=0)
    with pytest.raises(PlannerError) as exc:
        asyncio.run(agent.plan('Rede'))
    assert 'extra_forbidden' in str(exc.value)
    assert 'private-key-name' not in str(exc.value)
    assert 'private-value' not in str(exc.value)


def test_generated_python_fields_receive_specific_correction_feedback():
    candidate = {**proposal(), 'observed_resources': OBSERVATION}
    agent, requests, _, _ = build([completion(calls=[call()]), final(candidate), final(proposal())])
    result = asyncio.run(agent.plan('Rede'))
    assert result.observed_resources.node == 'flux-node5'
    feedback = json.loads(requests[-1]['messages'][-1]['content'])
    assert 'Remove observed_resources and software_versions' in feedback['instruction']


def test_missing_tools_are_visible_in_failure_diagnostic():
    agent, _, _, _ = build([final(proposal())], max_corrections=0)
    with pytest.raises(PlannerError, match='required tools without successful result: proxmox__get_resources'):
        asyncio.run(agent.plan('Rede'))


@pytest.mark.parametrize(('content', 'expected'), [
    ('', 'Empty response'),
    ('```json\n{}\n```', 'Markdown code fence'),
    ('{"status": "blocked" "reason": "x"}', 'line 1, column'),
    ('{"x":1,"x":2}', 'Duplicate JSON keys'),
    ('{"x":NaN}', 'Non-finite JSON numbers'),
])
def test_precise_format_diagnostic(content, expected):
    from worker.planner.results import ResultFormatError
    with pytest.raises(ResultFormatError, match=expected):
        parse_result(content)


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


def test_debug_disabled_does_not_write(monkeypatch):
    from unittest.mock import Mock
    import worker.planner.agent as module
    save = Mock()
    monkeypatch.setattr(module, 'save_invalid_response', save)
    agent, _, _, _ = build([completion(content='invalid')], max_corrections=0)
    with pytest.raises(PlannerError):
        asyncio.run(agent.plan('Rede'))
    save.assert_not_called()


def test_debug_write_failure_preserves_validation_error(tmp_path):
    path = tmp_path / 'file'
    path.write_text('existing')
    agent, _, _, _ = build([completion(content='invalid')], debug_dir=path, max_corrections=0)
    with pytest.raises(PlannerError, match='Debug response could not be saved'):
        asyncio.run(agent.plan('Rede'))
    assert path.read_text() == 'existing'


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


def test_extra_key_is_corrected_with_server_schema():
    extra = {**proposal(), 'note': 'not in the schema'}
    agent, requests, _, _ = build([completion(calls=[call()]), final(extra), final(proposal())])
    assert isinstance(asyncio.run(agent.plan('Rede')), PlanProposal)
    assert 'response_format' in requests[2] and 'tools' not in requests[2]


def test_missing_tool_correction_keeps_tools_and_no_schema():
    agent, requests, _, _ = build([final(proposal()), completion(calls=[call()]), final(proposal())])
    assert isinstance(asyncio.run(agent.plan('Rede')), PlanProposal)
    assert 'tools' in requests[1] and 'response_format' not in requests[1]


def test_constrained_correction_is_still_validated_and_bounded():
    truncated = json.dumps(proposal())[:-1]
    agent, requests, _, _ = build([completion(calls=[call()]), completion(content=truncated),
                                   completion(content=truncated)], max_corrections=1)
    with pytest.raises(PlannerError, match='correction limit'):
        asyncio.run(agent.plan('Rede'))
    assert len(requests) == 3


def test_client_refuses_response_format_with_tools():
    agent, requests, _, _ = build([])
    with pytest.raises(ValueError, match='cannot be combined'):
        asyncio.run(agent.client.complete([{'role': 'user', 'content': 'x'}],
                                          [{'type': 'function', 'function': {'name': 't'}}],
                                          response_format={'type': 'json_object'}))
    assert requests == []
