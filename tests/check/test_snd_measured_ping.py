import importlib.util
import subprocess
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location('measured_snd_check', Path('infrastructure/ansible/roles/check/files/snd_check.py'))
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)

SUMMARY = ('3 packets transmitted, 2 received, 33.3333% packet loss, time 2002ms\n'
           'rtt min/avg/max/mdev = 1.100/2.200/3.300/0.100 ms\n')


def expected(count=2):
    return dict(ues=[dict(imsi=f'00101000000000{i+1}', dnns=[dict(name='internet', subnet='192.168.100.0/24')])
                     for i in range(count)])


@pytest.mark.parametrize('code,summary,status', [(0, SUMMARY, 'pass'),
    (1, '3 packets transmitted, 0 received, 100% packet loss', 'fail'),
    (2, 'permission denied', 'unavailable'), (0, 'not a ping summary', 'unavailable')])
def test_parse_real_iputils_summary(code, summary, status):
    actual, metrics = checker.ping_measurements(summary, code)
    assert actual == status
    if status == 'unavailable': assert metrics == []
    elif status == 'fail': assert all(m['unit'] != 'ms' for m in metrics)
    else:
        assert next(m['value'] for m in metrics if m['name'] == 'rtt_avg') == 2.2
        assert next(m['value'] for m in metrics if m['name'] == 'loss') == 33.3333


def setup_runtime(monkeypatch, *, timeout=False):
    sent, processes = [], []
    monkeypatch.setattr(checker, 'namespace_for', lambda imsi, dnn, **kw: f'ns-{imsi}')
    monkeypatch.setattr(checker, 'tun_ip', lambda ns, **kw: f'192.168.100.{int(ns[-1])+20}')
    class Process:
        returncode = None
        def __init__(self, cmd, **kwargs):
            sent.append((cmd, kwargs))
            processes.append(self)
            self.killed = False
        def communicate(self, timeout=None):
            if timeout is not None and timeout_enabled:
                raise subprocess.TimeoutExpired('ping', timeout)
            self.returncode = 0
            return SUMMARY, None
        def poll(self): return self.returncode
        def kill(self): self.killed = True; self.returncode = -9
    timeout_enabled = timeout
    monkeypatch.setattr(checker.subprocess, 'Popen', Process)
    return sent, processes


def test_dynamic_ring_reuses_existing_ping_and_returns_metrics(monkeypatch):
    sent, _ = setup_runtime(monkeypatch)
    results = checker.check_peers(expected(3))
    assert [cmd[-1] for cmd, _ in sent] == ['192.168.100.22', '192.168.100.23', '192.168.100.21']
    assert all(kw['env']['LC_ALL'] == 'C' for _, kw in sent)
    pings = [c for c in results if c['name'] == 'ue_peer_ping']
    assert len(pings) == 3 and all(c['passed'] for c in pings)
    assert all('loss 33.3333%' in c['detail'] and 'RTT avg 2.2 ms' in c['detail'] for c in pings)
    assert all('measurements' not in c for c in pings)


@pytest.mark.parametrize('first_count,limit,total', [(20, 16, 20), (100, 64, 68)])
def test_later_dnn_is_not_starved_by_large_first_dnn(monkeypatch, first_count, limit, total):
    sent, _ = setup_runtime(monkeypatch)
    network = expected(first_count)
    for i in range(4):
        network['ues'].append(dict(imsi=f'00201000000000{i+1}', dnns=[dict(name='ims', subnet='192.168.101.0/24')]))
    monkeypatch.setattr(checker, 'namespace_for', lambda imsi, dnn, **kw: f'{dnn}-{imsi}')
    monkeypatch.setattr(checker, 'tun_ip', lambda ns, **kw: f"192.168.{101 if ns.startswith('ims') else 100}.{int(ns.split('-')[1][-3:])+20}")
    results = checker.check_peers(network, max_probes=limit)
    assert len(sent) == total
    assert sent[1][0][3].startswith('ims-')
    assert len([c for c in results if c['name'] == 'ue_peer_ping' and '/ims' in c['target']]) == 4
    assert next(c for c in results if c['name'] == 'ue_peer_coverage' and c['target'] == 'ims')['passed']


def test_timeout_reaps_owned_processes_without_inventing_loss(monkeypatch):
    _, processes = setup_runtime(monkeypatch, timeout=True)
    results = checker.check_peers(expected(2))
    pings = [c for c in results if c['name'] == 'ue_peer_ping']
    assert len(pings) == 2 and all(not c['passed'] and 'measurements' not in c for c in pings)
    assert all('timed out' in c['detail'] for c in pings)
    assert all(p.killed for p in processes)


def test_deadline_before_start_is_not_a_session_failure(monkeypatch):
    sent, _ = setup_runtime(monkeypatch)
    now = [0]
    monkeypatch.setattr(checker.time, 'monotonic', lambda: now[0])
    original = checker.start_ping
    def start(*args):
        process = original(*args)
        now[0] = 30
        return process
    monkeypatch.setattr(checker, 'start_ping', start)
    results = checker.check_peers(expected(3))
    skipped = [c for c in results if c.get('detail') == 'not started: time budget used']
    assert len(skipped) == 2 and all('measurements' not in c for c in skipped)
    assert not any(c['name'] == 'ue_peer_session' for c in results)
    assert not next(c for c in results if c['name'] == 'ue_peer_coverage')['passed']


def test_unavailable_internet_probe_cannot_prove_isolation(monkeypatch):
    _, _ = setup_runtime(monkeypatch)
    network = expected(1)
    network.update(nfs=[], gnbs=[])
    network['ues'][0].update(group='phones')
    network['ues'][0]['dnns'][0].update(nat=False, gateway='192.168.100.1')
    monkeypatch.setattr(checker, 'journal', lambda unit: 'Initial Registration is successful')
    original = checker.start_ping
    def start(ns, host):
        process = original(ns, host)
        if host == '8.8.8.8':
            def communicate(**kw):
                process.returncode = 2
                return '', 'permission denied'
            process.communicate = communicate
        return process
    monkeypatch.setattr(checker, 'start_ping', start)
    results = checker.check(network, 0, roles=['ue'])
    isolated = next(c for c in results if c['name'] == 'isolated')
    assert not isolated['passed'] and 'internet_measurements' not in isolated
    assert 'internet probe unavailable' in isolated['detail']


@pytest.mark.parametrize('count', [1, 2, 64, 65, 100])
def test_coverage_uses_preselected_sample_not_entire_dnn(monkeypatch, count):
    sent, _ = setup_runtime(monkeypatch)
    discovered = []
    def namespace(imsi, dnn, **kw):
        discovered.append(imsi)
        return imsi
    monkeypatch.setattr(checker, 'namespace_for', namespace)
    monkeypatch.setattr(checker, 'tun_ip', lambda ns, **kw: f'192.168.100.{int(ns.removeprefix("00101000000000"))+10}')
    results = checker.check_peers(expected(count))
    coverage = next(c for c in results if c['name'] == 'ue_peer_coverage')
    sample = min(count, 64)
    probes = sample if sample > 1 else 0
    assert len(discovered) == sample and len(sent) == probes
    assert coverage['passed']
    assert coverage['coverage'] == dict(total_ues=count, sampled_ues=sample, discovered_sessions=sample,
        expected_probes=probes, started_probes=probes, completed_probes=probes,
        scope='sample' if count > 64 else 'all_ues_ring')
    assert f'sample {sample}/{count} UEs' in coverage['detail']
    assert not any(c['name'] == 'ue_peer_session' for c in results)


def test_missing_sampled_session_stays_in_denominator(monkeypatch):
    setup_runtime(monkeypatch)
    monkeypatch.setattr(checker, 'tun_ip', lambda ns, **kw: None if ns.endswith('001') else f'192.168.100.{int(ns[-3:])+10}')
    results = checker.check_peers(expected(100))
    counts = next(c for c in results if c['name'] == 'ue_peer_coverage')['coverage']
    assert counts['sampled_ues'] == counts['expected_probes'] == 64
    assert counts['discovered_sessions'] == 63
    assert counts['started_probes'] == counts['completed_probes'] == 62
    assert len([c for c in results if c['name'] == 'ue_peer_session']) == 1
    assert not next(c for c in results if c['name'] == 'ue_peer_coverage')['passed']


def test_discovery_deadline_does_not_invent_missing_pdu_sessions(monkeypatch):
    setup_runtime(monkeypatch)
    now = [0]
    monkeypatch.setattr(checker.time, 'monotonic', lambda: now[0])
    def namespace(imsi, dnn, **kw):
        now[0] = 15
        return imsi
    monkeypatch.setattr(checker, 'namespace_for', namespace)
    results = checker.check_peers(expected(3))
    assert len([c for c in results if c['name'] == 'ue_peer_discovery']) == 3
    assert not any(c['name'] == 'ue_peer_session' for c in results)
    counts = next(c for c in results if c['name'] == 'ue_peer_coverage')['coverage']
    assert counts['sampled_ues'] == 3 and counts['discovered_sessions'] == 0


@pytest.mark.parametrize('code,output,loss,avg', [
    (1, 'PING 192.0.2.1 (192.0.2.1) 56(84) bytes of data.\n\n'
        '--- 192.0.2.1 ping statistics ---\n'
        '3 packets transmitted, 0 received, +3 errors, 100% packet loss, time 2040ms\n', 100, None),
    (0, '2 packets transmitted, 1 received, 50% packet loss, time 1001ms\n'
        'rtt min/avg/max/mdev = 0.021/0.021/0.021/0.000 ms\n', 50, .021),
    (0, '1 packets transmitted, 1 received, 0% packet loss, time 0ms\n'
        'rtt min/avg/max/mdev = 0.030/0.030/0.030/0.000 ms\n', 0, .030),
    (1, '3 packets transmitted, 1 received, 66.6667% packet loss, time 2034ms\n'
        'rtt min/avg/max/mdev = 2.000/2.000/2.000/0.000 ms\n', 66.6667, 2),
])
def test_iputils_packet_counts_and_missing_rtt(code, output, loss, avg):
    status, metrics = checker.ping_measurements(output, code)
    values = {m['name']: m['value'] for m in metrics}
    assert status == ('fail' if loss == 100 else 'pass')
    assert values['loss'] == loss and values.get('rtt_avg') == avg
    assert ('rtt_avg' in values) == (avg is not None)


@pytest.mark.parametrize('code,output', [(2, 'ping: socket: Operation not permitted'),
    (1, ''), (0, 'invalid summary'),
    (1, '7 packets transmitted, 0 received, 100% packet loss'),
    (0, '3 packets transmitted, 2 received, 100% packet loss')])
def test_errors_and_old_deadline_output_are_not_measured_loss(code, output):
    assert checker.ping_measurements(output, code) == ('unavailable', [])


def test_start_ping_has_count_and_external_timeout_without_deadline(monkeypatch):
    sent, _ = setup_runtime(monkeypatch)
    process = checker.start_ping('ns-test', '192.0.2.1')
    command, options = sent[0]
    assert command == ['ip', 'netns', 'exec', 'ns-test', 'ping', '-n', '-q', '-c', '3', '-W', '2', '192.0.2.1']
    assert options['env']['LC_ALL'] == 'C'
    checker.finish_ping(process)


def test_measured_total_loss_with_reachable_gateway_is_isolated(monkeypatch):
    setup_runtime(monkeypatch)
    network = expected(1)
    network.update(nfs=[], gnbs=[])
    network['ues'][0].update(group='phones')
    network['ues'][0]['dnns'][0].update(nat=False, gateway='192.168.100.1')
    monkeypatch.setattr(checker, 'journal', lambda unit: 'Initial Registration is successful')
    original = checker.start_ping
    def start(ns, host):
        process = original(ns, host)
        if host == '8.8.8.8':
            def communicate(**kw):
                process.returncode = 1
                return '3 packets transmitted, 0 received, +3 errors, 100% packet loss, time 2028ms\n', ''
            process.communicate = communicate
        return process
    monkeypatch.setattr(checker, 'start_ping', start)
    isolated = next(c for c in checker.check(network, 0, roles=['ue']) if c['name'] == 'isolated')
    assert isolated['passed'] and 'internet 8.8.8.8: loss 100%' in isolated['detail']
    assert 'gateway 192.168.100.1: loss 33.3333%; RTT avg 2.2 ms' in isolated['detail']
    assert 'RTT' not in isolated['detail'].split('internet 8.8.8.8:')[1]
    assert set(isolated) == {'name', 'target', 'passed', 'detail'}


def test_captured_real_iputils_runs_preserve_loss_and_absent_rtt():
    # Captured by executing the exact count-bounded command on the operator host,
    # not on a deployment VM. No networking is performed by this regression test.
    import json
    captures = json.loads(Path('tests/check/fixtures/iputils_count3.json').read_text())
    for captured in captures:
        status, metrics = checker.ping_measurements(captured['stdout'], captured['returncode'])
        values = {m['name']: m['value'] for m in metrics}
        assert values['transmitted'] == 3
        if captured['command'][-1] == '127.0.0.1':
            assert status == 'pass' and values['loss'] == 0 and values['rtt_avg'] > 0
        else:
            assert status == 'fail' and values['loss'] == 100
            assert 'rtt_avg' not in values


def test_slow_dnn_discovery_cannot_spend_other_dnns_allocation(monkeypatch):
    sent, _ = setup_runtime(monkeypatch)
    network = expected(2)
    for i in range(2):
        network['ues'].append(dict(imsi=f'00201000000000{i+1}', dnns=[dict(name='ims', subnet='192.168.101.0/24')]))
    now, supplied_limits = [0], []
    monkeypatch.setattr(checker.time, 'monotonic', lambda: now[0])
    def namespace(imsi, dnn, *, timeout=None):
        supplied_limits.append((dnn, timeout))
        if dnn == 'internet':
            now[0] += timeout
            raise subprocess.TimeoutExpired('ip', timeout)
        return imsi
    monkeypatch.setattr(checker, 'namespace_for', namespace)
    monkeypatch.setattr(checker, 'tun_ip', lambda ns, **kw: f'192.168.101.{int(ns[-1])+10}')
    results = checker.check_peers(network)
    assert len(sent) == 2 and all(cmd[-1].startswith('192.168.101.') for cmd, _ in sent)
    assert next(c for c in results if c['name'] == 'ue_peer_coverage' and c['target'] == 'ims')['passed']
    assert not next(c for c in results if c['name'] == 'ue_peer_coverage' and c['target'] == 'internet')['passed']
    assert supplied_limits[0] == ('internet', 3)
    assert not any(c['name'] == 'ue_peer_session' for c in results)
