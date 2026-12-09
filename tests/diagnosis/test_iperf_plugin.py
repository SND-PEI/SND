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
from worker.diagnosis.iperf import IperfQuery, validate_report
from worker.diagnosis.plugins import create_registry, InMemoryPluginRepository, RegistryError

A, B = '001010000000001', '001010000000002'
ARGS = dict(dnn='internet', source_imsi=A, destination_imsi=B)


@pytest.fixture
def request_data():
    spec = json.loads(Path('shared/examples/scenarios/s1.json').read_text())
    spec['ue_groups'][0]['count'] = 2
    return DiagnosisRequest(deployment_id=uuid4(), job_id=uuid4(), spec_id=uuid4(), spec_version=1,
        spec=spec, failure=dict(status='not_working', vms=[dict(role='all', vmid=130, ip='10.0.0.5')]))


def report(protocol='tcp'):
    metrics = [dict(name='sent_bitrate', value=1000000, unit='bps'),
               dict(name='received_bitrate', value=950000, unit='bps')]
    if protocol == 'tcp':
        metrics.append(dict(name='retransmits', value=2, unit='count'))
    else:
        metrics.extend(dict(name=n, value=v, unit=u) for n,v,u in (
            ('jitter', .8, 'ms'), ('packets', 100, 'count'), ('lost_packets', 5, 'count'), ('loss', 5, 'percent')))
    return dict(schema_version='1.0', **ARGS, protocol=protocol, duration=3, bitrate=1000000,
        source_ip='192.168.100.21', destination_ip='192.168.100.42',
        status='pass', detail='completed without performance threshold', measurements=metrics)


def registry(request, active=True, enabled=True):
    return create_registry(InMemoryPluginRepository([PluginMetadata(plugin_id='iperf', agent='diagnosis', name='iperf',
        description='throughput', version='1.0.0', enabled=enabled)]), request, allow_active_probes=active)


def execute(reg, arguments=None):
    async def scenario():
        await reg.load()
        return await reg.execute('iperf__run', ARGS if arguments is None else arguments)
    return asyncio.run(scenario())


@pytest.fixture(autouse=True)
def no_ssh(monkeypatch):
    monkeypatch.setattr(agent_tools, '_ssh', lambda *args, **kwargs: pytest.fail('unexpected SSH'))


@pytest.mark.parametrize('protocol', ['tcp', 'udp'])
def test_real_adapter_and_normalized_metrics(request_data, monkeypatch, protocol):
    sent = []
    monkeypatch.setattr(agent_tools, '_ssh', lambda host, command, **kw: (sent.append((host, command)) or (0, json.dumps(report(protocol)))))
    reg = registry(request_data)
    output = execute(reg, dict(**ARGS, protocol=protocol))
    evidence = output['evidence'][0]
    assert sent[0][0] == '10.0.0.5'
    assert sent[0][1] == ('sudo timeout --signal=TERM --kill-after=2 43 snd-check --iperf-json '
        f'--dnn internet --source-imsi {A} --destination-imsi {B} --protocol {protocol} --duration 3 --bitrate 1000000 --streams 1 --direction forward')
    assert evidence['tool'] == 'iperf'
    assert evidence['result']['status'] == 'pass'
    assert evidence['result']['coverage'] == dict(strategy='single', requested=1, executed=1)
    assert evidence['result']['measurements'][1]['value'] == 950000
    assert output['remaining_calls'] == 11


@pytest.mark.parametrize('active,enabled', [(False,True), (True,False)])
def test_requires_policy_and_metadata(request_data, active, enabled):
    with pytest.raises(RegistryError): execute(registry(request_data, active, enabled))


@pytest.mark.parametrize('changes', [dict(duration=0), dict(duration=31), dict(duration=True), dict(bitrate=0),
    dict(bitrate=100000001), dict(bitrate=True), dict(protocol='sctp'), dict(host='8.8.8.8'),
    dict(streams=5), dict(port=5201), dict(destination_imsi='1.2.3.4')])
def test_invalid_query_never_reaches_transport(request_data, changes):
    reg = registry(request_data)
    with pytest.raises(ValidationError): execute(reg, ARGS | changes)
    assert reg.remaining_calls == 12


@pytest.mark.parametrize('changes', [dict(dnn='foreign'), dict(destination_imsi=A), dict(destination_imsi='001010000000099')])
def test_foreign_or_identical_targets_rejected_before_budget(request_data, changes):
    reg = registry(request_data)
    with pytest.raises(RegistryError): execute(reg, ARGS | changes)
    assert reg.remaining_calls == 12


@pytest.mark.parametrize('change', [dict(source_ip='1.2.3.4'), dict(destination_ip='192.168.100.21'),
    dict(source_imsi=B), dict(duration=4), dict(protocol='udp'), dict(measurements=[]),
    dict(status='unavailable'), dict(bitrate=2000000)])
def test_untrusted_remote_report_rejected(request_data, monkeypatch, change):
    monkeypatch.setattr(agent_tools, '_ssh', lambda *a, **kw: (0,json.dumps(report() | change)))
    evidence = execute(registry(request_data))['evidence'][0]
    assert evidence['result']['status'] == 'unavailable'
    assert evidence['result']['measurements'] == []


@pytest.mark.parametrize('code,raw', [(2, ''), (124,''), (0,'not json'), (0,'x'*20000)])
def test_tool_failure_has_no_zero_throughput(request_data, monkeypatch, code, raw):
    monkeypatch.setattr(agent_tools, '_ssh', lambda *a, **kw: (code,raw))
    evidence = execute(registry(request_data))['evidence'][0]
    assert evidence['result']['status'] == 'unavailable'
    assert evidence['result']['measurements'] == []


def test_unavailable_session_and_shared_budget(request_data, monkeypatch):
    raw = report() | dict(status='unavailable', source_ip=None, measurements=[])
    calls=[]
    monkeypatch.setattr(agent_tools, '_ssh', lambda *a, **kw: (calls.append(a) or (0,json.dumps(raw))))
    reg=registry(request_data)
    for _ in range(12):
        assert execute(reg)['evidence'][0]['result']['status'] == 'unavailable'
    with pytest.raises(RegistryError): execute(reg)
    assert len(calls)==12


def test_udp_inconsistent_loss_and_nonfinite_metrics_rejected(request_data):
    raw=report('udp')
    raw['measurements'][-1]['value']=99
    with pytest.raises(ValueError): validate_report(request_data,IperfQuery(**ARGS,protocol='udp'),raw)
    raw=report()
    raw['measurements'][0]['value']=float('nan')
    with pytest.raises(ValueError): validate_report(request_data,IperfQuery(**ARGS),raw)


@pytest.mark.parametrize('direction', ['forward', 'reverse'])
def test_dynamic_parameters_cross_registry_and_ssh(request_data, monkeypatch, direction):
    params = dict(protocol='udp', duration=15, bitrate=20_000_000, streams=3, direction=direction)
    raw = report('udp') | params
    calls = []
    monkeypatch.setattr(agent_tools, '_ssh', lambda *a, **kw: (calls.append((a, kw)) or (0, json.dumps(raw))))
    result = execute(registry(request_data), ARGS | params)['evidence'][0]['result']
    assert result['status'] == 'pass'
    assert f'--direction {direction}' in calls[0][0][1]
    assert '--streams 3' in calls[0][0][1]
    assert calls[0][1]['timeout'] == 65


@pytest.mark.parametrize('status,executed,health', [('fail', 1, 'unhealthy'), ('unavailable', 0, 'unknown')])
def test_failure_propagates_through_report_and_health(request_data, monkeypatch, status, executed, health):
    from worker.diagnosis.agent import observed_health
    raw = report() | dict(status=status, measurements=[], detail='communication failure observed')
    monkeypatch.setattr(agent_tools, '_ssh', lambda *a, **kw: (0, json.dumps(raw)))
    reg = registry(request_data)
    output = execute(reg)
    assert output['evidence'][0]['result']['status'] == status
    assert output['evidence'][0]['result']['coverage']['executed'] == executed
    assert output['evidence'][0]['result']['measurements'] == []
    from shared.models.diagnosis import DiagnosisEvidence, DiagnosisResult
    baseline = DiagnosisEvidence(id='baseline', tool='get_checks', vm_role='all',
        output=dict(ok=True, checks=[dict(name='pdu_session', passed=True), dict(name='ue_peer_coverage', target='internet', passed=True)], error_lines=[]))
    assert observed_health(request_data, [baseline]) == 'healthy'
    assert observed_health(request_data, [baseline, *reg.evidence]) == health
    diagnostic = DiagnosisResult(deployment_id=request_data.deployment_id, job_id=request_data.job_id,
        spec_id=request_data.spec_id, spec_version=1, health=health, outcome='inconclusive',
        summary='Observed communication result', evidence=[baseline, *reg.evidence])
    restored = DiagnosisResult.model_validate_json(diagnostic.model_dump_json())
    assert restored.evidence[-1].result.status == status
    assert restored.evidence[-1].result.coverage.executed == executed


def test_limits_config_is_operator_owned_and_used_at_both_boundaries(monkeypatch, tmp_path):
    path = tmp_path / 'limits.json'
    path.write_text(json.dumps(dict(max_duration=60, max_aggregate_bitrate=500_000_000,
                                   max_streams=8, max_bytes=100_000_000)))
    monkeypatch.setenv('SND_IPERF_LIMITS', str(path))
    assert IperfQuery(**ARGS, bitrate=40_000_000, duration=4, streams=4).streams == 4
    with pytest.raises(ValueError): IperfQuery(**ARGS, bitrate=40_000_000, duration=6, streams=4)
    path.write_text('{"max_streams": true}')
    with pytest.raises(ValueError): IperfQuery(**ARGS)


def test_fail_without_live_addresses_is_rejected(request_data):
    with pytest.raises(ValueError):
        validate_report(request_data, IperfQuery(**ARGS), report() | dict(
            status='fail', source_ip=None, measurements=[]))



def test_authorization_uses_actual_dnn_membership_before_remote_attempt(request_data):
    from worker.diagnosis.authorization import authorize_ue_pair
    data = request_data.model_dump(mode='json')
    spec = json.loads(Path('shared/examples/scenarios/s3.json').read_text())
    # The scenario has one multi-DNN UE; add a second UE only to internet.
    extra = deepcopy(spec['ue_groups'][0])
    extra.update(id='internet-only', count=1, dnn_names=['internet'])
    spec['ue_groups'].append(extra)
    data['spec'] = spec
    request = DiagnosisRequest.model_validate_json(json.dumps(data))
    assert authorize_ue_pair(request, 'internet', A, B) == {'internet': [(A, B)]}
    with pytest.raises(ValueError):
        authorize_ue_pair(request, 'ims', A, B)
    reg = registry(request)
    with pytest.raises(RegistryError):
        execute(reg, ARGS | dict(dnn='ims'))
    assert reg.remaining_calls == 12
