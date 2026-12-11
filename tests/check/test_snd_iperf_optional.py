"""Exercise ordinary checker operations with broken/absent optional diagnostics."""
import builtins
import importlib.util
import json
import sys
from pathlib import Path

import pytest

SCRIPT = Path('infrastructure/ansible/roles/check/files/snd_check.py')
A, B = '001010000000001', '001010000000002'
DNN = dict(name='ims', subnet='192.168.100.0/24', gateway='192.168.100.1', nat=False)
EXPECTED = dict(nfs=['amf'], gnbs=['gnb1'], ues=[
    dict(imsi=i, group='phones', sst=1, sd=None, dnns=[DNN]) for i in (A, B)])


def load_checker():
    spec = importlib.util.spec_from_file_location('optional_snd_check', SCRIPT)
    checker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(checker)
    return checker


@pytest.mark.parametrize('problem', ['modules', 'binary', 'invalid_config', 'missing_config'])
@pytest.mark.parametrize('roles', ['core', 'gnb', 'ue', 'core,gnb,ue'])
def test_normal_cli_runs_without_optional_iperf(monkeypatch, tmp_path, capsys, problem, roles):
    imports = []
    original_import = builtins.__import__
    def guarded_import(name, *args, **kwargs):
        if name in ('snd_iperf_limits', 'shared.iperf_limits'):
            imports.append(name)
            if problem == 'modules':
                raise ModuleNotFoundError(name, name=name)
        return original_import(name, *args, **kwargs)
    monkeypatch.setattr(builtins, '__import__', guarded_import)
    config = tmp_path / 'limits.json'
    if problem == 'invalid_config': config.write_text('{"max_streams": false}')
    monkeypatch.setenv('SND_IPERF_LIMITS', str(config))
    checker = load_checker()
    commands = []
    def run(*cmd, **kwargs):
        commands.append(cmd)
        if 'iperf3' in cmd: return 127, 'iperf3 missing'
        if cmd[0] == 'mongosh': return 0, json.dumps([A, B])
        return 0, 'active'
    monkeypatch.setattr(checker, 'run', run)
    slices = '\n'.join(f'SUPI[imsi-{i}] DNN[ims] S_NSSAI[SST:1 SD:0xffffff]' for i in (A, B))
    registration = '\n'.join(f'[{i}|nas] Initial Registration is successful' for i in (A, B))
    monkeypatch.setattr(checker, 'journal', lambda unit: slices if unit == 'open5gs-amfd' else
                        'NG Setup procedure is successful' if unit == 'snd-gnb' else registration)
    monkeypatch.setattr(checker, 'namespace_for', lambda imsi, dnn, **kw: 'ns-' + imsi)
    monkeypatch.setattr(checker, 'tun_ip', lambda ns, **kw: '192.168.100.' + ('21' if ns.endswith('1') else '42'))
    probes = []
    class Ping:
        def __init__(self, namespace, host):
            probes.append((namespace, host))
            self.returncode = 1 if host == '8.8.8.8' else 0
        def poll(self): return self.returncode
        def communicate(self, **kw):
            return ('3 packets transmitted, 0 received, 100% packet loss' if self.returncode else
                    '3 packets transmitted, 3 received, 0% packet loss'), ''
    monkeypatch.setattr(checker, 'start_ping', Ping)
    monkeypatch.setattr(checker.os, 'geteuid', lambda: 0)
    expected_file = tmp_path / 'expected.json'
    expected_file.write_text(json.dumps(EXPECTED))
    monkeypatch.setattr(sys, 'argv', ['snd-check', '--expected', str(expected_file), '--roles', roles, '--timeout', '0'])
    assert checker.main() == 0
    report = json.loads(capsys.readouterr().out)
    assert report['ok'] is True and report['checks']
    assert imports == []
    assert not any('iperf3' in cmd for cmd in commands)
    if 'ue' in roles:
        assert len(probes) == 6  # Internet, gateway and normal directed ring.
        assert any(c['name'] == 'ue_peer_coverage' and c['passed'] for c in report['checks'])


@pytest.mark.parametrize('problem', ['modules', 'invalid_config', 'missing_config'])
def test_optional_failure_is_unavailable_without_starting_traffic(monkeypatch, tmp_path, problem):
    checker = load_checker()
    original_import = builtins.__import__
    def guarded_import(name, *args, **kwargs):
        if name in ('snd_iperf_limits', 'shared.iperf_limits') and problem == 'modules':
            raise ModuleNotFoundError(name, name=name)
        return original_import(name, *args, **kwargs)
    monkeypatch.setattr(builtins, '__import__', guarded_import)
    config = tmp_path / 'limits.json'
    if problem == 'invalid_config': config.write_text('{"max_streams": false}')
    monkeypatch.setenv('SND_IPERF_LIMITS', str(config))
    monkeypatch.setattr(checker.subprocess, 'Popen', lambda *a, **kw: pytest.fail('must not launch traffic'))
    result = checker.iperf_ues(EXPECTED, dnn='ims', source_imsi=A, destination_imsi=B)
    assert result['status'] == 'unavailable'
    assert result['measurements'] == []
    assert 'safety limits' in result['detail']
