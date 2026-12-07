import json
import subprocess

import pytest

from worker.deployment import agent_tools

ONE_VM = [{"role": "all", "vmid": 130, "ip": "10.0.0.5"}]
THREE_VMS = [{"role": "core", "vmid": 131, "ip": "10.0.0.5"}, {"role": "gnb", "vmid": 132, "ip": "10.0.0.6"},
             {"role": "ue", "vmid": 133, "ip": "10.0.0.7"}]


@pytest.fixture(autouse=True)
def no_key(monkeypatch):
    # not the real .env's key
    monkeypatch.setattr(agent_tools, "ssh_key", lambda: None)


def fake_ssh(code, stdout="", stderr=""):
    def run(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, code, stdout, stderr)
    return run


def test_get_checks(monkeypatch):
    report = {"ok": False, "checks": [{"name": "ping", "target": "001010000000001/internet",
                                       "passed": False, "detail": "8.8.8.8 unreachable"}], "error_lines": []}
    # snd-check exits 1 when a check fails: still a valid report
    monkeypatch.setattr(subprocess, "run", fake_ssh(1, json.dumps(report)))
    assert agent_tools.get_checks(ONE_VM) == report

    # VM unreachable: same shape, reason in error_lines
    monkeypatch.setattr(subprocess, "run", fake_ssh(255, stderr="Connection timed out"))
    result = agent_tools.get_checks(ONE_VM)
    assert result["ok"] is False and result["checks"] == []
    assert "Connection timed out" in result["error_lines"][0]


def test_get_checks_without_vms_is_not_ok():
    assert agent_tools.get_checks([])["ok"] is False


def test_get_checks_on_three_vms(monkeypatch):
    sent = []

    def run(cmd, **kwargs):
        sent.append((cmd[-2], cmd[-1]))
        check = {"name": cmd[-1].split()[-1], "target": None, "passed": True, "detail": ""}
        return subprocess.CompletedProcess(cmd, 0, json.dumps({"ok": True, "checks": [check], "error_lines": []}), "")

    monkeypatch.setattr(subprocess, "run", run)
    result = agent_tools.get_checks(THREE_VMS)

    # each VM checks only its own part; the answers are joined
    assert sent == [("atnoguser@10.0.0.5", "sudo snd-check --timeout 5 --roles core"),
                    ("atnoguser@10.0.0.6", "sudo snd-check --timeout 5 --roles gnb"),
                    ("atnoguser@10.0.0.7", "sudo snd-check --timeout 5 --roles ue")]
    assert result["ok"] is True and [c["name"] for c in result["checks"]] == ["core", "gnb", "ue"]


def test_read_logs(monkeypatch):
    lines = [{"source": "amf", "time": "2026-11-21T09:22:15.424+00:00",
              "line": "[amf] WARNING: [suci-0-001-01-0000-0-0-0000000001] Registration reject [7]"}]
    sent = []

    def run(cmd, **kwargs):
        sent.append(cmd[-1])
        return subprocess.CompletedProcess(cmd, 0, json.dumps(lines), "")

    monkeypatch.setattr(subprocess, "run", run)
    assert agent_tools.read_logs(ONE_VM, "amf", contains="reject") == lines

    # the agent's text stays one quoted argument, never a shell command
    agent_tools.read_logs(ONE_VM, "amf", contains="x; reboot")
    assert sent[-1].endswith("--contains 'x; reboot'")

    # unknown source: the script's error comes back as is
    monkeypatch.setattr(subprocess, "run", fake_ssh(2, json.dumps({"error": "unknown source 'sshd'"})))
    assert agent_tools.read_logs(ONE_VM, "sshd") == {"error": "unknown source 'sshd'"}


@pytest.mark.parametrize("source, ip", [("amf", "10.0.0.5"), ("gnb", "10.0.0.6"), ("ue:ues", "10.0.0.7")])
def test_read_logs_picks_the_vm(monkeypatch, source, ip):
    hosts = []
    monkeypatch.setattr(subprocess, "run",
                        lambda cmd, **kw: hosts.append(cmd[-2]) or subprocess.CompletedProcess(cmd, 0, "[]", ""))

    agent_tools.read_logs(THREE_VMS, source)

    assert hosts == [f"atnoguser@{ip}"]


def test_ssh_uses_snd_key(monkeypatch):
    sent = []
    monkeypatch.setattr(subprocess, "run",
                        lambda cmd, **kw: sent.append(cmd) or subprocess.CompletedProcess(cmd, 0, "[]", ""))
    monkeypatch.setattr(agent_tools, "ssh_key", lambda: "/secrets/snd_key")
    agent_tools.read_logs(ONE_VM, "amf")
    assert sent[-1][1:3] == ["-i", "/secrets/snd_key"]

    monkeypatch.setattr(agent_tools, "ssh_key", lambda: None)
    agent_tools.read_logs(ONE_VM, "amf")
    assert "-i" not in sent[-1]


def test_peer_tool_uses_ue_vm_and_fixed_command(monkeypatch):
    sent = []
    def ssh(host, cmd):
        sent.append((host, cmd))
        return 0, json.dumps(dict(ok=True, checks=[], error_lines=[]))
    monkeypatch.setattr(agent_tools, '_ssh', ssh)
    agent_tools.get_ue_connectivity(THREE_VMS)
    assert sent == [('10.0.0.7', 'sudo snd-check --ue-peers-only')]
    assert 'error' in agent_tools.get_ue_connectivity([])


def test_old_checker_does_not_look_healthy(monkeypatch):
    monkeypatch.setattr(agent_tools, '_ssh', lambda *a: (2, 'old checker'))
    assert 'error' in agent_tools.get_ue_connectivity(ONE_VM)
