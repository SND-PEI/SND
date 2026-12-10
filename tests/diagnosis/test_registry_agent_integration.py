"""Integration boundaries: actual registry/agent/client adapters, controlled I/O only."""
import asyncio
import json
import threading
from copy import deepcopy
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from shared.models.diagnosis import DiagnosisRequest
from shared.models.plugin import PluginMetadata
from worker.diagnosis.agent import DiagnosisAgent
from worker.diagnosis.session import DiagnosisSession
from worker.diagnosis.plugins import InMemoryPluginRepository
from worker.diagnosis import __main__ as cli
from worker.deployment import agent_tools
from worker.planner.client import AssistantMessage, SkynetClient, SkynetSettings

A,B='001010000000001','001010000000002'
PAIR=dict(dnn='internet',source_imsi=A,destination_imsi=B)


@pytest.fixture
def request_data():
    spec=json.loads(Path('shared/examples/scenarios/s1.json').read_text())
    spec['ue_groups'][0]['count']=2
    return DiagnosisRequest(deployment_id=uuid4(),job_id=uuid4(),spec_id=uuid4(),spec_version=1,
        spec=spec,failure=dict(status='not_working',vms=[dict(role='all',vmid=130,ip='10.0.0.5')]))


def iperf_report(protocol='tcp'):
    metrics=[dict(name='sent_bitrate',value=1000000,unit='bps'),dict(name='received_bitrate',value=800000,unit='bps')]
    if protocol=='udp':
        metrics += [dict(name=n,value=v,unit=u) for n,v,u in [('jitter',.5,'ms'),('packets',10,'count'),
                    ('lost_packets',2,'count'),('loss',20,'percent')]]
    return dict(schema_version='1.0',**PAIR,protocol=protocol,duration=3,bitrate=1000000,
        source_ip='192.168.100.21',destination_ip='192.168.100.42',status='pass',detail='completed',measurements=metrics)


def final(outcome='inconclusive',**kwargs):
    return AssistantMessage(role='assistant',content=json.dumps(dict(outcome=outcome,summary='Observações recolhidas',**kwargs)))


def call(name,arguments=None,id='c1'):
    return AssistantMessage(role='assistant',tool_calls=[dict(id=id,type='function',function=dict(name=name,arguments=json.dumps(arguments or {})))])


class Client:
    def __init__(self,*answers):self.answers=list(answers);self.sent=[]
    async def complete(self,messages,tools):
        self.sent.append((deepcopy(messages),deepcopy(tools)))
        return self.answers.pop(0)


def repo(*names):
    return InMemoryPluginRepository([PluginMetadata(plugin_id=n,agent='diagnosis',name=n,description=n,version='1.0.0',enabled=True) for n in names])


@pytest.fixture
def transport(monkeypatch):
    commands=[]
    def ssh(host,command,**kwargs):
        commands.append((host,command))
        if '--iperf-json' in command:return 0,json.dumps(iperf_report('udp' if '--protocol udp' in command else 'tcp'))
        if 'snd-logs' in command:return 0,json.dumps([dict(source='amf',time='now',line='PDU session observed')])
        return 0,json.dumps(dict(ok=True,checks=[dict(name='pdu_session',passed=True),dict(name='ue_peer_coverage',target='internet',passed=True)],error_lines=[]))
    monkeypatch.setattr(agent_tools,'_ssh',ssh)
    return commands


@pytest.fixture
def investigation(monkeypatch, transport):
    """The first observation has incomplete coverage; a later refresh completes it.

    This exercises model-driven tools after admission without disabling the
    healthy-baseline shortcut. All transport and normalization code still runs.
    """
    original = agent_tools.get_checks
    first = True
    def checks(vms):
        nonlocal first
        report = original(vms)
        if first:
            first = False
            report['ok'] = False
            report['checks'].append(dict(name='ue_peer_coverage', target='internet', passed=False))
        return report
    monkeypatch.setattr(agent_tools, 'get_checks', checks)


def refresh():
    return call('checks__get_checks', id='refresh-checks')


def test_skynet_discovers_and_executes_iperf_and_logs(request_data,transport,investigation):
    answers=[refresh(),call('iperf__run',PAIR),call('logs__read_logs',dict(source='amf'),id='c2'), final('healthy')]
    payloads=[]
    def handler(request):
        payload=json.loads(request.content);payloads.append(payload)
        assert {t['function']['name'] for t in payload['tools']}=={'checks__get_checks','logs__read_logs','iperf__run'}
        if len(payloads)>1:
            evidence=json.loads(payload['messages'][-1]['content'])
            assert evidence['observed_health']=='healthy'
            assert 'no performance acceptance thresholds' in evidence['scope']
        answer=answers.pop(0)
        return httpx.Response(200,json=dict(choices=[dict(finish_reason='tool_calls' if answer.tool_calls else 'stop',
            message=answer.model_dump(exclude_none=True))]))
    client=SkynetClient(SkynetSettings(api_key='test'),transport=httpx.MockTransport(handler))
    result=asyncio.run(DiagnosisAgent(client,allow_active_probes=True).run(request_data))
    assert result.health=='healthy' and result.summary=='Observações recolhidas'
    assert [e.tool for e in result.evidence]==['deployment_result','get_checks','get_checks','iperf','read_logs']
    assert len(transport)==4 and all(host=='10.0.0.5' for host,_ in transport)
    assert 'proposal' not in result.model_dump()


@pytest.mark.parametrize('plugin', ['ping','iperf'])
def test_disabled_tool_cannot_be_called_or_bypassed(request_data,transport,plugin,investigation):
    client=Client(call(plugin+'__run',PAIR if plugin=='iperf' else {}),final())
    result=asyncio.run(DiagnosisAgent(client,repository=repo('checks','logs'),allow_active_probes=True).run(request_data))
    assert len(transport)==1
    assert {t['function']['name'] for t in client.sent[0][1]}=={'checks__get_checks','logs__read_logs'}
    assert json.loads(client.sent[1][0][-1]['content'])=={'error':'invalid_tool_or_arguments'}
    assert all(e.tool!=plugin for e in result.evidence)


def test_active_probes_default_off_for_programmatic_agent(request_data,transport,investigation):
    client=Client(call('iperf__run',PAIR),final())
    result=asyncio.run(DiagnosisAgent(client).run(request_data))
    assert len(transport)==1 and result.health=='unknown'
    assert {t['function']['name'] for t in client.sent[0][1]}=={'checks__get_checks','logs__read_logs'}
    assert json.loads(client.sent[0][0][1]['content'])['unavailable_initial_tools']==[]


def test_existing_peer_checks_are_used_without_a_ping_plugin(request_data,transport):
    result=asyncio.run(DiagnosisAgent(Client(final()),repository=repo('checks')).run(request_data))
    assert result.health=='healthy' and len(transport)==1
    assert '--ping-json' not in transport[0][1]


@pytest.mark.parametrize('raw',[{'error':'missing binary'}, iperf_report()|dict(status='unavailable',measurements=[])])
def test_selected_unavailable_probe_blocks_healthy(request_data,transport,monkeypatch,raw,investigation):
    monkeypatch.setattr(agent_tools,'run_ue_iperf',lambda *a,**k:raw)
    client=Client(refresh(),call('iperf__run',PAIR),final())
    result=asyncio.run(DiagnosisAgent(client,allow_active_probes=True).run(request_data))
    assert result.health=='unknown'
    assert result.evidence[-1].result.status=='unavailable'


@pytest.mark.parametrize('protocol',['tcp','udp'])
def test_iperf_metrics_not_a_performance_verdict(request_data,transport,protocol,investigation):
    client=Client(refresh(),call('iperf__run',PAIR|dict(protocol=protocol)),final())
    result=asyncio.run(DiagnosisAgent(client,allow_active_probes=True).run(request_data))
    assert result.health=='healthy'
    assert result.summary=='Observações recolhidas'
    assert result.evidence[-1].result.measurements[1].value==800000
    assert 'NOT that network performance is good' in client.sent[0][0][0]['content']


def test_discovery_failure_is_safe_and_does_not_call_provider(request_data,transport):
    client=Client()
    result=asyncio.run(DiagnosisAgent(client,repository=repo('unknown'),allow_active_probes=True).run(request_data))
    assert result.health=='unknown' and client.sent==[] and transport==[]


def test_timeout_during_probe_cannot_return_healthy(request_data,transport,monkeypatch,investigation):
    release=threading.Event()
    def slow(*args,**kwargs):release.wait(2);return iperf_report()
    monkeypatch.setattr(agent_tools,'run_ue_iperf',slow)
    async def scenario():
        try:
            result=await DiagnosisAgent(Client(refresh(),call('iperf__run',PAIR)),allow_active_probes=True,timeout_seconds=.1).run(request_data)
            assert result.health=='unknown' and result.outcome=='inconclusive'
            assert len(result.evidence)==3
            return result
        finally:release.set()
    result=asyncio.run(scenario())
    assert len(result.evidence)==3


@pytest.mark.parametrize('protocol', ['tcp', 'udp'])
def test_no_model_cli_runs_explicit_iperf_via_same_registry(request_data,transport,protocol):
    result=asyncio.run(cli.execute(request_data,checks_only=True,tests=[dict(tool='iperf__run',arguments=PAIR|dict(protocol=protocol))]))
    assert [e['tool'] for e in result['evidence']]==['deployment_result','get_checks','iperf']
    assert len(transport)==2 and '--iperf-json' in transport[-1][1]


def test_cli_operator_metadata_and_test_files(tmp_path,request_data,transport,capsys):
    request=tmp_path/'request.json';request.write_text(request_data.model_dump_json())
    plugins=tmp_path/'plugins.json';plugins.write_text(json.dumps([dict(plugin_id='checks',name='checks',description='checks',version='1.0.0',enabled=True)]))
    output=tmp_path/'checks-result.json'
    assert cli.main(['--request',str(request),'--checks-only','--plugins',str(plugins),'--no-active-probes','--output',str(output)])==0
    assert 'Network checks' in capsys.readouterr().out
    data=json.loads(output.read_text())
    assert data['health']=='healthy' and len(transport)==1
    tests=tmp_path/'tests.json';tests.write_text(json.dumps([dict(tool='iperf__run',arguments=PAIR)]))
    output=tmp_path/'iperf-result.json'
    assert cli.main(['--request',str(request),'--checks-only','--tests',str(tests),'--output',str(output)])==0
    assert 'iPerf' in capsys.readouterr().out
    data=json.loads(output.read_text())
    assert data['evidence'][-1]['tool']=='iperf'


def test_cli_invalid_explicit_test_rejected_before_io(request_data,transport):
    with pytest.raises(ValueError):
        asyncio.run(cli.execute(request_data,checks_only=True,tests=[dict(tool='iperf__run',arguments=PAIR|dict(bitrate=0))]))
    assert transport==[]


def test_unavailable_evidence_cannot_support_a_cause(request_data,transport,monkeypatch,investigation):
    monkeypatch.setattr(agent_tools,'run_ue_iperf',lambda *a,**k:iperf_report()|dict(status='unavailable',measurements=[]))
    client=Client(refresh(),call('iperf__run',PAIR),final('diagnosed',cause='Network broken',cause_evidence_ids=['e4']))
    result=asyncio.run(DiagnosisAgent(client,allow_active_probes=True,max_corrections=0).run(request_data))
    assert result.outcome=='inconclusive' and result.cause is None


def test_unexecuted_budget_rejection_preserves_healthy_baseline(request_data,transport):
    # Use successful measurements, so only the unexecuted last call prevents healthy.
    async def scenario():
        session=DiagnosisSession(request_data,allow_active_probes=True)
        await session.start()
        for _ in range(11):
            await session.execute('iperf__run',PAIR)
        from worker.diagnosis.plugins import RegistryError
        with pytest.raises(RegistryError):await session.execute('iperf__run',PAIR)
        assert session.health=='healthy' and not session.pending_probes
    asyncio.run(scenario())


def test_healthy_baseline_does_not_call_unavailable_provider(request_data,transport):
    from worker.planner.client import PlannerError
    class Unavailable:
        async def complete(self,*args):raise PlannerError('private provider details')
    result=asyncio.run(DiagnosisAgent(Unavailable(),allow_active_probes=True).run(request_data))
    assert result.health=='healthy' and result.outcome=='healthy'
    assert 'private provider' not in result.model_dump_json()


def test_iperf_udp_success_does_not_erase_unavailable_tcp(request_data,transport,monkeypatch,investigation):
    def run(*a,protocol,**kw):
        return iperf_report(protocol) if protocol=='udp' else iperf_report()|dict(status='unavailable',measurements=[])
    monkeypatch.setattr(agent_tools,'run_ue_iperf',run)
    client=Client(refresh(),call('iperf__run',PAIR),call('iperf__run',PAIR|dict(protocol='udp'),id='c2'),final())
    result=asyncio.run(DiagnosisAgent(client,allow_active_probes=True).run(request_data))
    assert result.health=='unknown'



def test_three_vm_agent_routes_probes_to_ue_and_logs_to_core(request_data,transport,investigation):
    data=request_data.model_dump(mode='json')
    spec=data['spec'];vm=spec['virtual_machines'][0]
    spec['virtual_machines']=[vm|dict(id='vm-'+r,name='snd-'+r) for r in ('core','gnb','ue')]
    spec['core']['vm_id']='vm-core'
    spec['gnbs'][0]['vm_id']='vm-gnb'
    spec['ue_groups'][0]['vm_id']='vm-ue'
    data['failure']['vms']=[dict(role=r,vmid=130+i,ip=f'10.0.0.{5+i}') for i,r in enumerate(('core','gnb','ue'))]
    request=DiagnosisRequest.model_validate_json(json.dumps(data))
    client=Client(refresh(),call('iperf__run',PAIR),call('logs__read_logs',dict(source='amf'),id='c2'),final())
    result=asyncio.run(DiagnosisAgent(client,allow_active_probes=True).run(request))
    assert result.health=='healthy'
    assert [host for host,_ in transport]==['10.0.0.5','10.0.0.6','10.0.0.7','10.0.0.5','10.0.0.6','10.0.0.7','10.0.0.7','10.0.0.5']
    assert [e.vm_role for e in result.evidence[1:]]==['core','gnb','ue','core','gnb','ue','ue','core']


@pytest.fixture
def round_session(monkeypatch):
    """Observe real session admissions without replacing registry execution."""
    created = []
    def create(*args, **kwargs):
        session = DiagnosisSession(*args, **kwargs)
        execute = session.execute
        calls = []
        async def record(name, arguments):
            calls.append(name)
            return await execute(name, arguments)
        session.execute = record
        created.append((session, calls))
        return session
    monkeypatch.setattr('worker.diagnosis.agent.DiagnosisSession', create)
    return created


@pytest.mark.parametrize('name, arguments', [
    ('checks__get_checks', {}), ('logs__read_logs', {'source': 'amf'}),
    ('iperf__run', PAIR), ('iperf__run', PAIR | {'protocol': 'udp'}),
])
def test_final_round_rejects_unadvertised_tools_before_session_execution(
        request_data, transport, investigation, round_session, name, arguments):
    client = Client(call(name, arguments))
    result = asyncio.run(DiagnosisAgent(client, allow_active_probes=True, max_rounds=1).run(request_data))
    session, executions = round_session[0]
    assert client.sent[0][1] == []
    assert executions == ['checks__get_checks']
    assert len(transport) == 1 and len(result.evidence) == 2
    assert not session.pending_probes
    assert result.health == 'unknown' and result.outcome == 'inconclusive'
    assert len(client.sent) == 1


def test_final_round_accepts_valid_answer_after_an_authorized_refresh(
        request_data, transport, investigation, round_session):
    client = Client(refresh(), final('healthy'))
    result = asyncio.run(DiagnosisAgent(client, max_rounds=2).run(request_data))
    session, executions = round_session[0]
    assert client.sent[0][1] and client.sent[1][1] == []
    assert executions == ['checks__get_checks', 'checks__get_checks']
    assert len(transport) == 2 and not session.pending_probes
    assert result.health == result.outcome == 'healthy'
    assert result.summary == 'Observações recolhidas'


def test_call_budget_disables_execution_for_the_same_round(
        request_data, transport, investigation, round_session):
    client = Client(refresh(), call('iperf__run', PAIR), final('healthy'))
    result = asyncio.run(DiagnosisAgent(client, allow_active_probes=True,
                                       max_rounds=3, max_tool_calls=1).run(request_data))
    session, executions = round_session[0]
    assert client.sent[1][1] == client.sent[2][1] == []
    assert executions == ['checks__get_checks', 'checks__get_checks']
    assert len(transport) == 2 and len(result.evidence) == 3
    assert not session.pending_probes and result.health == result.outcome == 'healthy'


def test_evidence_budget_disables_execution_before_registry_admission(
        request_data, transport, investigation, round_session):
    batch = call('logs__read_logs', {'source': 'amf'})
    batch.tool_calls = [call('logs__read_logs', {'source': 'amf'}, id=f'log-{i}').tool_calls[0]
                        for i in range(11)]
    client = Client(batch, call('iperf__run', PAIR, id='extra'), final())
    result = asyncio.run(DiagnosisAgent(client, allow_active_probes=True, max_rounds=3).run(request_data))
    session, executions = round_session[0]
    assert session.registry.remaining_calls == 0
    assert client.sent[0][1] and client.sent[1][1] == client.sent[2][1] == []
    assert executions == ['checks__get_checks'] + ['logs__read_logs'] * 11
    assert len(transport) == 12 and len(result.evidence) == 13
    assert not session.pending_probes
    assert result.health == 'unknown' and result.outcome == 'inconclusive'


def test_repeated_unavailable_calls_exhaust_rounds_without_changing_observed_health(
        request_data, transport, investigation, round_session):
    client = Client(refresh(), call('not_available', id='bad'), call('iperf__run', PAIR, id='last'))
    result = asyncio.run(DiagnosisAgent(client, allow_active_probes=True, max_rounds=3).run(request_data))
    session, executions = round_session[0]
    assert len(client.sent) == 3 and client.sent[-1][1] == []
    assert executions == ['checks__get_checks', 'checks__get_checks']
    assert len(transport) == 2 and len(result.evidence) == 3 and not session.pending_probes
    assert result.health == 'healthy' and result.outcome == 'inconclusive'
