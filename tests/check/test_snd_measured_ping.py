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


def test_later_dnn_is_not_starved_by_large_first_dnn(monkeypatch):
    first_count = 100
    limit = 64
    total = 68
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


def test_slow_dnn_discovery_is_not_paid_by_the_other_dnn(monkeypatch):
    setup_runtime(monkeypatch)
    network = expected(2)
    for i in range(2):
        network['ues'].append(dict(imsi=f'00201000000000{i+1}', dnns=[dict(name='ims', subnet='192.168.101.0/24')]))
    now = [0]
    monkeypatch.setattr(checker.time, 'monotonic', lambda: now[0])
    def namespace(imsi, dnn, *, timeout):
        if dnn == 'internet':  # answers at the last moment
            now[0] += timeout
        return f'{dnn}-{imsi}'
    def address(ns, *, timeout):
        if ns.startswith('internet'):
            now[0] += timeout
            raise subprocess.TimeoutExpired('ip', timeout)
        return f'192.168.101.{int(ns[-1])+10}'
    monkeypatch.setattr(checker, 'namespace_for', namespace)
    monkeypatch.setattr(checker, 'tun_ip', address)
    coverage = {c['target']: c['passed'] for c in checker.check_peers(network) if c['name'] == 'ue_peer_coverage'}
    assert coverage == {'internet': False, 'ims': True}
