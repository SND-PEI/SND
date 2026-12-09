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
    monkeypatch.setattr(checker, 'namespace_for', lambda imsi, dnn: f'ns-{imsi}')
    monkeypatch.setattr(checker, 'tun_ip', lambda ns: f'192.168.100.{int(ns[-1])+20}')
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
    assert all('loss 33.3333%' in c['detail'] and 'RTT min/avg/max 1.1/2.2/3.3 ms' in c['detail'] for c in pings)
    assert all(next(m['value'] for m in c['measurements'] if m['name'] == 'rtt_avg') == 2.2 for c in pings)


def test_later_dnn_is_not_starved_by_large_first_dnn(monkeypatch):
    sent, _ = setup_runtime(monkeypatch)
    network = expected(20)
    for i in range(4):
        network['ues'].append(dict(imsi=f'00201000000000{i+1}', dnns=[dict(name='ims', subnet='192.168.101.0/24')]))
    monkeypatch.setattr(checker, 'namespace_for', lambda imsi, dnn: f'{dnn}-{imsi}')
    monkeypatch.setattr(checker, 'tun_ip', lambda ns: f"192.168.{101 if ns.startswith('ims') else 100}.{int(ns.split('-')[1][-3:])+20}")
    results = checker.check_peers(network, max_probes=16)
    assert len(sent) == 20
    assert len([c for c in results if c['name'] == 'ue_peer_ping' and '/ims' in c['target']]) == 4
    assert next(c for c in results if c['name'] == 'ue_peer_coverage' and c['target'] == 'ims')['passed']


def test_timeout_reaps_owned_processes_without_inventing_loss(monkeypatch):
    _, processes = setup_runtime(monkeypatch, timeout=True)
    results = checker.check_peers(expected(2))
    pings = [c for c in results if c['name'] == 'ue_peer_ping']
    assert len(pings) == 2 and all(not c['passed'] and c['measurements'] == [] for c in pings)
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
    assert len(skipped) == 2 and all(c['measurements'] == [] for c in skipped)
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
    assert not isolated['passed'] and isolated['internet_measurements'] == []
    assert 'internet probe unavailable' in isolated['detail']
