"""The agent with the real plugins and a fake SSH."""
import asyncio
import json
import threading
from copy import deepcopy
from pathlib import Path
from uuid import uuid4

import httpx
import pytest

from shared.models.diagnosis import DiagnosisRequest
from shared.models.network_spec import ContractModel
from shared.models.plugin import PluginMetadata
from worker.deployment import agent_tools
from worker.diagnosis.agent import DiagnosisAgent
from worker.diagnosis.plugins import InMemoryPluginRepository, RegistryError, create_registry
from worker.diagnosis.session import DiagnosisSession
from worker.planner.client import AssistantMessage, SkynetClient, SkynetSettings
from worker.planner.plugins import PluginRegistry as PlannerRegistry
from worker.plugins import PluginRegistry, PluginTool


@pytest.fixture
def deployment_request():
    return DiagnosisRequest(deployment_id=uuid4(), job_id=uuid4(), spec_id=uuid4(), spec_version=1,
                            spec=json.loads(Path('shared/examples/scenarios/s1.json').read_text()),
                            failure=dict(status='not_working', vms=[dict(role='all', vmid=130, ip='10.0.0.5')]))


def metadata(plugin_id, **overrides):
    return PluginMetadata(**dict(dict(plugin_id=plugin_id, name=plugin_id, description='diagnostic tool',
                                     version='1.0.0', enabled=True), **overrides))


def repository(*records):
    return InMemoryPluginRepository(records or [metadata('checks'), metadata('logs')])


@pytest.fixture(autouse=True)
def no_ssh(monkeypatch):
    def fail(*args, **kwargs):
        pytest.fail('unexpected SSH')
    monkeypatch.setattr(agent_tools, '_ssh', fail)


class NoArgs(ContractModel):
    pass


class ExampleProbe:
    plugin_id = 'example'
    version = '1.0.0'
    def get_tools(self):
        return [PluginTool('probe', 'Bounded test', NoArgs, lambda _: {}, False, 'active_probe'),
                PluginTool('restart', 'Mutation', NoArgs, lambda _: pytest.fail('mutation executed'), False, 'mutation')]


def test_shared_probe_policy_prepares_future_tools_but_planner_stays_read_only():
    repo = repository(metadata('example'))
    factories = {'example': lambda _: ExampleProbe()}
    planner = PlannerRegistry(repo, factories)
    asyncio.run(planner.load())
    assert planner.list_tools() == []
    shared = PluginRegistry(repo, factories, allowed_effects=frozenset({'observation', 'active_probe'}))
    asyncio.run(shared.load())
    assert [t['name'] for t in shared.list_tools()] == ['example__probe']
    assert asyncio.run(shared.execute('example__probe', {})) == {}
    with pytest.raises(RegistryError): asyncio.run(shared.execute('example__restart', {}))
    with pytest.raises(ValueError): PluginRegistry(repo, factories, allowed_effects=frozenset({'mutation'}))


def test_separate_requests_cannot_redirect_each_others_ssh(deployment_request, monkeypatch):
    other = deployment_request.model_copy(deep=True)
    other.failure.vms[0].ip = '10.0.0.9'
    hosts = []
    monkeypatch.setattr(agent_tools, '_ssh', lambda host, cmd: (hosts.append(host) or 0, '[]'))
    async def scenario():
        a = create_registry(repository(), deployment_request)
        b = create_registry(repository(), other)
        await a.load()
        await b.load()
        await asyncio.gather(a.execute('logs__read_logs', {'source': 'amf'}),
                             b.execute('logs__read_logs', {'source': 'amf'}))
        assert a.remaining_calls == b.remaining_calls == 11
    asyncio.run(scenario())
    assert sorted(hosts) == ['10.0.0.5', '10.0.0.9']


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


def test_disabled_tool_cannot_be_called_or_bypassed(request_data, transport, investigation):
    plugin = 'iperf'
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


def test_interrupted_probe_stays_unresolved_until_the_same_probe_completes(request_data, transport, monkeypatch):
    request_data.spec.ue_groups[0].count = 3
    interrupted = True
    def run(*args, **kwargs):
        if interrupted:
            raise RuntimeError('interrupted')
        return iperf_report(kwargs['protocol']) | {'destination_imsi': kwargs['destination_imsi']}
    monkeypatch.setattr(agent_tools, 'run_ue_iperf', run)
    async def scenario():
        nonlocal interrupted
        session = DiagnosisSession(request_data, allow_active_probes=True)
        await session.start()
        assert session.health == 'healthy'
        with pytest.raises(RegistryError):
            await session.execute('iperf__run', PAIR)
        interrupted = False
        for other in ({'protocol': 'udp'}, {'destination_imsi': '001010000000003'}):
            await session.execute('iperf__run', PAIR | other)
            assert session.health == 'unknown'
        await session.execute('iperf__run', PAIR)
        assert session.health == 'healthy'
    asyncio.run(scenario())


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
