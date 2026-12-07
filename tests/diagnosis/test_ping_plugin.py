import asyncio
import json
from copy import deepcopy
from pathlib import Path
from uuid import uuid4

import pytest
from pydantic import ValidationError
from shared.models.diagnosis import DiagnosisRequest
from shared.models.plugin import PluginMetadata
from worker.deployment import agent_tools
from worker.diagnosis.ping import PingQuery
from worker.diagnosis.plugins import create_registry, InMemoryPluginRepository, RegistryError

A, B = '001010000000001', '001010000000002'


@pytest.fixture
def request_data():
    spec = json.loads(Path('shared/examples/scenarios/s1.json').read_text())
    spec['ue_groups'][0]['count'] = 2
    return DiagnosisRequest(deployment_id=uuid4(), job_id=uuid4(), spec_id=uuid4(), spec_version=1,
                            spec=spec, failure=dict(status='not_working', vms=[dict(role='all', vmid=130, ip='10.0.0.5')]))


def registry(request, *, active=True, enabled=True):
    return create_registry(InMemoryPluginRepository([PluginMetadata(plugin_id='ping', name='Ping',
                           description='ICMP', version='1.0.0', enabled=enabled)]), request, allow_active_probes=active)


def report():
    metrics = [dict(name='transmitted', value=3, unit='count'), dict(name='received', value=3, unit='count'),
               dict(name='loss', value=0, unit='percent'), dict(name='rtt_avg', value=2, unit='ms'),
               dict(name='rtt_min', value=1, unit='ms'), dict(name='rtt_max', value=3, unit='ms')]
    return dict(schema_version='1.0', groups=[dict(dnn='internet', coverage=dict(strategy='ring', requested=2, executed=2))],
                probes=[dict(dnn='internet', source_imsi=s, destination_imsi=d, source_ip=ip1, destination_ip=ip2,
                             status='pass', detail='echo replies', measurements=deepcopy(metrics))
                        for s, d, ip1, ip2 in [(A, B, '192.168.100.21', '192.168.100.42'),
                                               (B, A, '192.168.100.42', '192.168.100.21')]])


@pytest.fixture(autouse=True)
def no_ssh(monkeypatch):
    monkeypatch.setattr(agent_tools, '_ssh', lambda *args: pytest.fail('unexpected SSH'))


def execute(reg, arguments=None):
    async def scenario():
        await reg.load()
        return await reg.execute('ping__run', arguments or {})
    return asyncio.run(scenario())


def test_plugin_uses_real_adapter_and_preserves_per_pair_measurements(request_data, monkeypatch):
    sent = []
    def ssh(host, command):
        sent.append((host, command))
        return 0, json.dumps(report())
    monkeypatch.setattr(agent_tools, '_ssh', ssh)
    reg = registry(request_data)
    data = execute(reg)
    evidence = data['evidence'][0]
    assert sent == [('10.0.0.5', 'sudo snd-check --ping-json --packets 3 --max-pairs 16')]
    assert evidence['tool'] == 'ping' and evidence['vm_role'] == 'all'
    assert evidence['result']['status'] == 'pass'
    assert evidence['result']['coverage'] == dict(strategy='ring', requested=2, executed=2)
    assert evidence['output']['probes'][0]['measurements'][3] == dict(name='rtt_avg', value=2.0, unit='ms')
    assert data['remaining_calls'] == 11


@pytest.mark.parametrize('active,enabled', [(False, True), (True, False)])
def test_probe_requires_policy_and_enabled_metadata(request_data, active, enabled):
    reg = registry(request_data, active=active, enabled=enabled)
    asyncio.run(reg.load())
    assert reg.list_tools() == []
    with pytest.raises(RegistryError): asyncio.run(reg.execute('ping__run', {}))


@pytest.mark.parametrize('args', [dict(host='1.2.3.4'), dict(packets=True), dict(packets=6), dict(max_pairs=17),
    dict(source_imsi=A), dict(dnn='internet', source_imsi=A, destination_imsi=A),
    dict(dnn='internet', source_imsi='1.2.3.4', destination_imsi=B)])
def test_invalid_parameters_reach_no_transport(request_data, args):
    reg = registry(request_data)
    with pytest.raises(ValidationError): execute(reg, args)
    assert reg.remaining_calls == 12


@pytest.mark.parametrize('args', [dict(dnn='foreign'), dict(dnn='internet', source_imsi=A, destination_imsi='001010000000099')])
def test_foreign_dnn_or_ue_is_rejected_before_budget(request_data, args):
    reg = registry(request_data)
    with pytest.raises(RegistryError): execute(reg, args)
    assert reg.remaining_calls == 12


@pytest.mark.parametrize('mutation', ['coverage', 'wrong_pair', 'wrong_pool', 'packet_count', 'loss', 'unit', 'metrics_on_error', 'duplicate', 'missing', 'status'])
def test_invalid_reports_are_unavailable_not_success(request_data, monkeypatch, mutation):
    data = report()
    p = data['probes'][0]
    if mutation == 'coverage': data['groups'][0]['coverage']['executed'] = 1
    elif mutation == 'wrong_pair': p['destination_imsi'] = '001010000000099'
    elif mutation == 'wrong_pool': p['destination_ip'] = '10.45.0.2'
    elif mutation == 'packet_count': p['measurements'][0]['value'] = 5
    elif mutation == 'loss': p['measurements'][2]['value'] = 100
    elif mutation == 'unit': p['measurements'][3]['unit'] = 'bps'
    elif mutation == 'metrics_on_error': p['status'] = 'unavailable'
    elif mutation == 'duplicate': data['probes'][1] = deepcopy(p)
    elif mutation == 'missing': data['groups'][0]['missing_sessions'] = [A]
    else: p['status'] = 'fail'
    monkeypatch.setattr(agent_tools, 'run_ue_ping', lambda *a, **k: data)
    item = execute(registry(request_data))['evidence'][0]
    assert item['result']['status'] == 'unavailable' and 'error' in item['output']


def test_partial_coverage_and_no_peers_are_explicit(request_data, monkeypatch):
    data = report()
    data['probes'] = data['probes'][:1]
    data['groups'][0]['coverage']['executed'] = 1
    monkeypatch.setattr(agent_tools, 'run_ue_ping', lambda *a, **k: data)
    assert execute(registry(request_data), {'max_pairs': 1})['evidence'][0]['result']['status'] == 'partial'
    spec = request_data.spec.model_dump(mode='json')
    spec['ue_groups'][0]['count'] = 1
    single = DiagnosisRequest.model_validate({**request_data.model_dump(), 'spec': spec})
    data['probes'] = []
    data['groups'][0]['coverage'].update(requested=0, executed=0)
    assert execute(registry(single))['evidence'][0]['result']['status'] == 'not_applicable'


def test_actual_loss_is_measured_failure_not_unavailability(request_data, monkeypatch):
    data = report()
    p = data['probes'][0]
    p.update(status='fail', measurements=[dict(name='transmitted', value=3, unit='count'),
                                        dict(name='received', value=0, unit='count'), dict(name='loss', value=100, unit='percent')])
    monkeypatch.setattr(agent_tools, 'run_ue_ping', lambda *a, **k: data)
    item = execute(registry(request_data))['evidence'][0]
    assert item['result']['status'] == 'fail'
    assert item['output']['probes'][0]['measurements'][-1]['value'] == 100


def test_legacy_checker_or_timeout_is_unavailable(request_data, monkeypatch):
    monkeypatch.setattr(agent_tools, '_ssh', lambda *a: (2, 'unsupported flag'))
    assert execute(registry(request_data))['evidence'][0]['result']['status'] == 'unavailable'


def test_explicit_pair_is_bound_to_ue_vm_in_three_vm_layout(request_data, monkeypatch):
    data = report()
    data['probes'] = data['probes'][:1]
    data['groups'][0]['coverage'].update(strategy='single', requested=1, executed=1)
    from shared.models.diagnosis import DeploymentVM
    request_data.failure.vms = [DeploymentVM(role=r, vmid=130+i, ip=f'10.0.0.{5+i}') for i,r in enumerate(('core', 'gnb', 'ue'))]
    calls = []
    monkeypatch.setattr(agent_tools, '_ssh', lambda host, cmd: (calls.append((host, cmd)) or 0, json.dumps(data)))
    item = execute(registry(request_data), dict(dnn='internet', source_imsi=A, destination_imsi=B))['evidence'][0]
    assert item['vm_role'] == 'ue' and calls[0][0] == '10.0.0.7'
    assert '--source-imsi '+A in calls[0][1] and '--destination-imsi '+B in calls[0][1]


def test_oversized_report_cannot_keep_a_success_result(request_data, monkeypatch):
    data = report()
    data['probes'][0]['detail'] = 'x' * 17000
    monkeypatch.setattr(agent_tools, 'run_ue_ping', lambda *a, **k: data)
    item = execute(registry(request_data))['evidence'][0]
    assert item['result']['status'] == 'unavailable' and 'probes' not in item['output']


def test_pair_and_log_plugins_share_budget(request_data, monkeypatch):
    from worker.diagnosis.evidence import EvidenceCollector, LogQuery
    from worker.diagnosis.ping import PingQuery
    monkeypatch.setattr(agent_tools, 'run_ue_ping', lambda *a, **k: report())
    monkeypatch.setattr(agent_tools, 'read_logs', lambda *a, **k: [])
    collector = EvidenceCollector(request_data)
    collector.logs(LogQuery(source='amf'))
    for _ in range(11): collector.ping(PingQuery())
    with pytest.raises(RuntimeError): collector.ping(PingQuery())
    assert collector.remaining_calls == 0


def test_transport_timeout_has_no_fabricated_loss(request_data, monkeypatch):
    import subprocess
    def fail(*args): raise subprocess.TimeoutExpired('ssh', 30)
    monkeypatch.setattr(agent_tools, '_ssh', fail)
    item = execute(registry(request_data))['evidence'][0]
    assert item['result']['status'] == 'unavailable' and item['result']['measurements'] == []
