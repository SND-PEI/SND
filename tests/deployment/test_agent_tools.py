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
