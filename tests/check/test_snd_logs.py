import importlib.util
import json
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[2] / "infrastructure/ansible/roles/check/files/snd_logs.py"
spec = importlib.util.spec_from_file_location("snd_logs", SCRIPT)
snd_logs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(snd_logs)


def entry(us, message):
    # journald writes lines with colour codes as a list of bytes, plain lines as text
    msg = list(message.encode()) if "\x1b" in message else message
    return json.dumps({"__REALTIME_TIMESTAMP": str(us), "MESSAGE": msg})


# Real AMF lines from the unknown-IMSI break test (2026-11-21), colours included.
AMF_JOURNAL = "\n".join([
    entry(1795252935424000, "\x1b[33m11/21 09:22:15.424\x1b[0m: [amf] WARNING: "
          "[suci-0-001-01-0000-0-0-0000000001] Registration reject [7] (../src/amf/nas-path.c:213)"),
    entry(1795252935425000, "11/21 09:22:15.425: [gmm] WARNING: [imsi-001010000000001] Failure in transaction"),
    entry(1795252936000000, "11/21 09:22:16.000: [amf] INFO: [imsi-001010000000002] Registration complete"),
])


def test_snd_logs():
    # only known sources map to a unit
    assert snd_logs.unit_for("amf") == "open5gs-amfd"
    assert snd_logs.unit_for("gnb:gnb-1") == "snd-gnb@gnb-1"
    assert snd_logs.unit_for("ue:ues-embb") == "snd-ue@ues-embb"
    assert snd_logs.unit_for("upf:edge") == "snd-upf@edge"
    for bad in ("sshd", "nrf:edge", "gnb", "gnb:x;reboot", "ue:x;reboot", "../amf"):
        with pytest.raises(ValueError):
            snd_logs.unit_for(bad)

    # contains filters (any case), colours removed, oldest first
    lines = snd_logs.pick(AMF_JOURNAL, "amf", "REJECT", 50)
    assert lines == [{"source": "amf", "time": "2026-11-21T09:22:15.424+00:00",
                      "line": "11/21 09:22:15.424: [amf] WARNING: [suci-0-001-01-0000-0-0-0000000001] "
                              "Registration reject [7] (../src/amf/nas-path.c:213)"}]

    # limit keeps the last lines
    last = snd_logs.pick(AMF_JOURNAL, "amf", None, 1)
    assert len(last) == 1 and last[0]["line"].endswith("Registration complete")


def test_snd_logs_errors(monkeypatch, capsys):
    def fake_run(stdout="", returncode=0, stderr=""):
        return lambda *a, **kw: snd_logs.subprocess.CompletedProcess(a, returncode, stdout, stderr)

    # unit never started: error, not the whole unit history
    monkeypatch.setattr(snd_logs.subprocess, "run", fake_run(stdout="\n"))
    with pytest.raises(ValueError):
        snd_logs.journal_cmd("snd-gnb@gnb-1", "deploy")

    # journalctl fails: error and exit 2, not an empty list
    monkeypatch.setattr(snd_logs.subprocess, "run", fake_run(returncode=1, stderr="No journal files were found."))
    monkeypatch.setattr(snd_logs.sys, "argv", ["snd-logs", "amf", "--since", "5"])
    assert snd_logs.main() == 2
    assert json.loads(capsys.readouterr().out) == {"error": "journalctl failed: No journal files were found."}
