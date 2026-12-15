"""Representative checker reports with controlled runtime, never a live-VM claim."""
import builtins
import importlib.util
import io
import ipaddress
import json
from pathlib import Path
from uuid import uuid4

import pytest

from shared.models.diagnosis import DiagnosisRequest
from shared.models.network_spec import NetworkSpec
from worker.config_generator.derive import derive
from worker.config_generator.render import _expected
from worker.deployment import agent_tools
from worker.diagnosis.agent import observed_health
from worker.diagnosis.evidence import EvidenceCollector, MAX_OUTPUT_BYTES, MAX_ITEMS

spec = importlib.util.spec_from_file_location('sized_checker', Path('infrastructure/ansible/roles/check/files/snd_check.py'))
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)


def simulated_report(monkeypatch, scenario='s2', count=None, module=checker):
    data = json.loads(Path(f'shared/examples/scenarios/{scenario}.json').read_text())
    if count is not None:
        data['ue_groups'][0]['count'] = count
    network = NetworkSpec.model_validate(data)
    expected = json.loads(_expected(network, derive(network)))
    sessions = {}
    for i, ue in enumerate(expected['ues']):
        for dnn in ue['dnns']:
            sessions[f"{ue['imsi']}/{dnn['name']}"] = (str(ipaddress.ip_network(dnn['subnet']).network_address + i + 2), dnn['nat'])
    def run(*cmd):
        if cmd[0] == 'mongosh':
            return 0, json.dumps([ue['imsi'] for ue in expected['ues']])
        if cmd[0] == 'systemctl':
            return 0, 'active'
        if cmd[0] == 'nft':
            return 0, '\n'.join(f"ip saddr {d['subnet']} oifname != ogstun masquerade"
                                for ue in expected['ues'] for d in ue['dnns'] if d['nat'])
        return 0, ''
    def journal(unit):
        if unit == 'snd-gnb':
            return 'NG Setup procedure is successful'
        if unit == 'open5gs-amfd':
            return '\n'.join(f"UE SUPI[imsi-{ue['imsi']}] DNN[{d['name']}] S_NSSAI[SST:{ue['sst']} SD:0x{ue['sd'] or 'ffffff'}]"
                             for ue in expected['ues'] for d in ue['dnns'])
        return '\n'.join(f"[{ue['imsi']}|nas] Initial Registration is successful\n[nas] Initial Registration is successful"
                         for ue in expected['ues'])
    class Process:
        returncode = None
        def __init__(self, namespace, host):
            self.isolated = host == '8.8.8.8' and not sessions[namespace][1]
        def communicate(self, **kw):
            self.returncode = 1 if self.isolated else 0
            return ('3 packets transmitted, 0 received, 100% packet loss, time 2030ms\n' if self.isolated else
                    '3 packets transmitted, 3 received, 0% packet loss, time 2002ms\n'
                    'rtt min/avg/max/mdev = 0.100/0.200/0.300/0.010 ms\n'), ''
        def poll(self): return self.returncode
        def kill(self): self.returncode = -9
    monkeypatch.setattr(module, 'run', run)
    monkeypatch.setattr(module, 'journal', journal)
    monkeypatch.setattr(module, 'namespace_for', lambda imsi, dnn, **kw: f'{imsi}/{dnn}')
    monkeypatch.setattr(module, 'tun_ip', lambda ns, **kw: sessions[ns][0])
    monkeypatch.setattr(module, 'start_ping', Process)
    monkeypatch.setattr(module, 'open', lambda path, *a, **k: io.StringIO('1') if path == '/proc/sys/net/ipv4/ip_forward'
                        else builtins.open(path, *a, **k), raising=False)
    checks = module.check(expected, timeout=0)
    return network, dict(ok=all(c['passed'] for c in checks), checks=checks, error_lines=[])


def request_for(network):
    return DiagnosisRequest(deployment_id=uuid4(), job_id=uuid4(), spec_id=uuid4(),
        spec_version=network.revision, spec=network, purpose='health_check',
        failure=dict(status='ok', vms=[dict(role='all', vmid=130, ip='10.0.0.5')]))


def encoded_size(value):
    return len(json.dumps(value, ensure_ascii=False).encode())


@pytest.mark.parametrize('scenario,count', [('s1', None), ('s2', None), ('s3', 2), ('s2', 64), ('s2', 65), ('s2', 100)])
def test_checker_reports_reach_agent_with_bounded_explicit_aggregation(monkeypatch, scenario, count):
    network, report = simulated_report(monkeypatch, scenario, count)
    assert report['ok']
    assert not any(key in c for c in report['checks'] for key in ('measurements', 'gateway_measurements', 'internet_measurements'))
    monkeypatch.setattr(agent_tools, 'get_checks', lambda vms: report)
    request = request_for(network)
    collector = EvidenceCollector(request)
    item = collector.checks()[0]
    assert 'error' not in item.output and item.result.status == 'pass'
    assert encoded_size(item.output) <= MAX_OUTPUT_BYTES
    assert len(item.output['checks']) <= MAX_ITEMS
    assert observed_health(request, collector.evidence) == 'healthy'
    if len(report['checks']) > MAX_ITEMS or encoded_size(report) > MAX_OUTPUT_BYTES:
        summary = item.output['report_summary']
        assert summary['total_checks'] == len(report['checks'])
        assert summary['omitted_checks'] == len(report['checks']) - len(item.output['checks'])
        assert summary['omitted_failed'] == 0 and not summary['details_complete']
        assert any(c['name'] == 'ue_peer_coverage' for c in item.output['checks'])
    else:
        assert item.output == report


def test_large_report_reaches_model_once_without_duplicate_ring(monkeypatch):
    import asyncio
    from worker.diagnosis.agent import DiagnosisAgent
    from worker.planner.client import AssistantMessage
    network, report = simulated_report(monkeypatch, 's2', 100)
    calls = []
    def checks(vms):
        calls.append(vms)
        return report
    monkeypatch.setattr(agent_tools, 'get_checks', checks)
    class Model:
        async def complete(self, messages, tools):
            assert {t['function']['name'] for t in tools} == {'checks__get_checks', 'logs__read_logs'}
            context = json.loads(messages[1]['content'])
            assert context['observed_health'] == 'healthy'
            evidence = context['evidence'][1]['output']
            assert 'error' not in evidence
            assert evidence['report_summary']['total_checks'] == len(report['checks'])
            assert evidence['report_summary']['omitted_checks'] > 0
            assert any(c['name'] == 'ue_peer_coverage' for c in evidence['checks'])
            return AssistantMessage(role='assistant', content=json.dumps(dict(outcome='healthy', summary='Selected checks passed')))
    result = asyncio.run(DiagnosisAgent(Model()).run(request_for(network)))
    assert result.health == 'healthy' and len(calls) == 1
