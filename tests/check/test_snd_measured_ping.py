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


def test_dynamic_ring_uses_live_namespace_and_ip(monkeypatch):
    sent, _ = setup_runtime(monkeypatch)
    report = checker.ping_ues(expected(3))
    assert [cmd[-1] for cmd, _ in sent] == ['192.168.100.22', '192.168.100.23', '192.168.100.21']
    assert [cmd[3] for cmd, _ in sent] == [f'ns-00101000000000{i}' for i in (1, 2, 3)]
    assert all(kw['env']['LC_ALL'] == 'C' for _, kw in sent)
    assert report['groups'][0]['coverage'] == dict(strategy='ring', requested=3, executed=3)
    assert all(p['status'] == 'pass' for p in report['probes'])


def test_explicit_pair_is_directional_and_sample_limits_are_visible(monkeypatch):
    sent, _ = setup_runtime(monkeypatch)
    report = checker.ping_ues(expected(3), dnn='internet', source_imsi='001010000000001', destination_imsi='001010000000003')
    assert len(sent) == 1 and sent[0][0][-1] == '192.168.100.23'
    assert report['groups'][0]['coverage'] == dict(strategy='single', requested=1, executed=1)
    sent.clear()
    report = checker.ping_ues(expected(3), max_pairs=1)
    assert len(sent) == 1
    assert report['groups'][0]['coverage'] == dict(strategy='ring', requested=3, executed=1)


def test_single_ue_has_no_fabricated_ping(monkeypatch):
    sent, _ = setup_runtime(monkeypatch)
    report = checker.ping_ues(expected(1))
    assert sent == [] and report['probes'] == []
    assert report['groups'][0]['coverage']['requested'] == 0


def test_missing_or_duplicate_address_prevents_probe(monkeypatch):
    sent, _ = setup_runtime(monkeypatch)
    monkeypatch.setattr(checker, 'tun_ip', lambda ns: '192.168.100.21')
    report = checker.ping_ues(expected(2))
    assert sent == []
    assert len(report['groups'][0]['missing_sessions']) == 2
    assert all(p['status'] == 'unavailable' and p['measurements'] == [] for p in report['probes'])


def test_timeout_kills_only_owned_processes(monkeypatch):
    _, processes = setup_runtime(monkeypatch, timeout=True)
    report = checker.ping_ues(expected(2))
    assert all(p.killed for p in processes)
    assert report['groups'][0]['coverage']['executed'] == 0
    assert all(p['status'] == 'unavailable' for p in report['probes'])


@pytest.mark.parametrize('kwargs', [dict(packets=0), dict(packets=6), dict(max_pairs=17), dict(packets=True),
    dict(source_imsi='001010000000001'), dict(dnn='other')])
def test_invalid_runtime_parameters_are_rejected(monkeypatch, kwargs):
    sent, _ = setup_runtime(monkeypatch)
    with pytest.raises(ValueError): checker.ping_ues(expected(2), **kwargs)
    assert sent == []


def test_invalid_summary_number_does_not_crash_batch():
    assert checker.ping_measurements('3 packets transmitted, 2 received, 3..3% packet loss', 0) == ('unavailable', [])


def test_process_start_failure_has_no_measurement(monkeypatch):
    setup_runtime(monkeypatch)
    def fail(*a, **k): raise OSError('no ping')
    monkeypatch.setattr(checker.subprocess, 'Popen', fail)
    report = checker.ping_ues(expected(2))
    assert report['groups'][0]['coverage']['executed'] == 0
    assert all(p['status'] == 'unavailable' and not p['measurements'] for p in report['probes'])
