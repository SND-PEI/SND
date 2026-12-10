"""Normal commands have no implicit deadline; peer discovery remains bounded."""
import subprocess
from types import SimpleNamespace

from tests.check.test_snd_check import snd_check


def test_normal_journal_and_database_commands_have_no_five_second_timeout(monkeypatch):
    calls = []
    def slow_command(cmd, *, capture_output, text, timeout):
        calls.append((cmd, timeout))
        # Represents a successful command taking longer than the old limit.
        if timeout is not None:
            raise subprocess.TimeoutExpired(cmd, timeout)
        output = 'invocation' if cmd[0] == 'systemctl' else 'slow command completed'
        return SimpleNamespace(returncode=0, stdout=output, stderr='')
    monkeypatch.setattr(snd_check.subprocess, 'run', slow_command)
    assert snd_check.journal('open5gs-amfd') == 'slow command completed'
    assert snd_check.run('mongosh', 'open5gs')[0] == 0
    assert snd_check.run('nft', 'list', 'ruleset')[0] == 0
    assert all(timeout is None for _, timeout in calls)
    assert {cmd[0] for cmd, _ in calls} == {'systemctl', 'journalctl', 'mongosh', 'nft'}


def test_peer_discovery_timeout_becomes_failed_evidence(monkeypatch):
    calls = []
    def timeout_command(cmd, *, capture_output, text, timeout):
        calls.append(timeout)
        raise subprocess.TimeoutExpired(cmd, timeout)
    monkeypatch.setattr(snd_check.subprocess, 'run', timeout_command)
    expected = {'ues': [dict(imsi='001010000000001', dnns=[dict(name='internet', subnet='192.168.100.0/24')])]}
    results = snd_check.check_peers(expected)
    assert calls and all(0 < timeout <= 5 for timeout in calls)
    assert any(c['name'] in ('ue_peer_session', 'ue_peer_discovery') and not c['passed'] for c in results)
    assert any(c['name'] == 'ue_peer_coverage' and not c['passed'] for c in results)
