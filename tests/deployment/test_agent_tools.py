import json
import subprocess

from worker.deployment import agent_tools


def fake_ssh(code, stdout="", stderr=""):
    def run(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, code, stdout, stderr)
    return run


def test_get_checks(monkeypatch):
    report = {"ok": False, "checks": [{"name": "ping", "target": "001010000000001/internet",
                                       "passed": False, "detail": "8.8.8.8 unreachable"}], "error_lines": []}
    # snd-check exits 1 when a check fails: still a valid report
    monkeypatch.setattr(subprocess, "run", fake_ssh(1, json.dumps(report)))
    assert agent_tools.get_checks("10.0.0.5") == report

    # VM unreachable: same shape, reason in error_lines
    monkeypatch.setattr(subprocess, "run", fake_ssh(255, stderr="Connection timed out"))
    result = agent_tools.get_checks("10.0.0.5")
    assert result["ok"] is False and result["checks"] == []
    assert "Connection timed out" in result["error_lines"][0]


def test_read_logs(monkeypatch):
    lines = [{"source": "amf", "time": "2026-11-21T09:22:15.424+00:00",
              "line": "[amf] WARNING: [suci-0-001-01-0000-0-0-0000000001] Registration reject [7]"}]
    sent = []

    def run(cmd, **kwargs):
        sent.append(cmd[-1])
        return subprocess.CompletedProcess(cmd, 0, json.dumps(lines), "")

    monkeypatch.setattr(subprocess, "run", run)
    assert agent_tools.read_logs("10.0.0.5", "amf", contains="reject") == lines

    # the agent's text stays one quoted argument, never a shell command
    agent_tools.read_logs("10.0.0.5", "amf", contains="x; reboot")
    assert sent[-1].endswith("--contains 'x; reboot'")

    # unknown source: the script's error comes back as is
    monkeypatch.setattr(subprocess, "run", fake_ssh(2, json.dumps({"error": "unknown source 'sshd'"})))
    assert agent_tools.read_logs("10.0.0.5", "sshd") == {"error": "unknown source 'sshd'"}


def test_ssh_uses_snd_key(monkeypatch):
    sent = []
    monkeypatch.setattr(subprocess, "run",
                        lambda cmd, **kw: sent.append(cmd) or subprocess.CompletedProcess(cmd, 0, "{}", ""))
    monkeypatch.setenv("SND_SSH_KEY", "/secrets/snd_key")
    agent_tools.get_checks("10.0.0.5")
    assert sent[-1][1:3] == ["-i", "/secrets/snd_key"]
    assert "StrictHostKeyChecking=no" in sent[-1]

    monkeypatch.delenv("SND_SSH_KEY")
    agent_tools.get_checks("10.0.0.5")
    assert "-i" not in sent[-1]
