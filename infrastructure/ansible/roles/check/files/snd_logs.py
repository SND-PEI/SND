#!/usr/bin/env python3
"""snd-logs: read one log of the deployed network, like a safe grep.

  snd-logs <source> [--contains TEXT] [--since deploy|MINUTES] [--limit N]

source: a core NF (amf, smf, upf, ...), an extra AMF, SMF or UPF (upf:<name>, ...), gnb:<id>, or ue:<group>.
Prints JSON: [{source, time, line}], oldest first, at most --limit lines.
Run as root (reads the journal). Standard library only.
"""

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime, timezone

NFS = ("nrf", "scp", "ausf", "udm", "udr", "pcf", "nssf", "bsf", "amf", "smf", "upf")
MAX_LIMIT = 200
ANSI = re.compile(r"\x1b\[[0-9;]*m")
ID = re.compile(r"^[a-z0-9-]+$")


def unit_for(source: str) -> str:
    """Log source -> systemd unit. Only known sources: the caller can't name any unit."""
    if source in NFS:
        return f"open5gs-{source}d"
    kind, _, name = source.partition(":")
    if kind in ("amf", "smf", "upf", "gnb", "ue") and ID.match(name):
        return f"snd-{kind}@{name}"
    raise ValueError(f"unknown source {source!r}; use one of {', '.join(NFS)}, <amf|smf|upf>:<name>, gnb:<id>, ue:<group>")


def validate_since(since: str) -> str:
    if since != "deploy" and not since.isdigit():
        raise ValueError("--since must be 'deploy' or a number of minutes")
    return since


def journal_cmd(unit: str, since: str) -> list[str]:
    cmd = ["journalctl", "-u", unit, "-o", "json", "--no-pager"]
    if since == "deploy":
        # only the unit's current run (every deploy restarts it)
        inv = subprocess.run(["systemctl", "show", unit, "-p", "InvocationID", "--value"],
                             capture_output=True, text=True).stdout.strip()
        if not inv:  # never started: don't show old runs' lines as current
            raise ValueError(f"{unit} has no current run; use --since MINUTES")
        return ["journalctl", f"_SYSTEMD_INVOCATION_ID={inv}", "-o", "json", "--no-pager"]
    return cmd + ["--since", f"-{int(since)} min"]


def pick(journal_json: str, source: str, contains: str | None, limit: int) -> list[dict]:
    """Journal JSON lines -> the last `limit` entries that contain the text (any case)."""
    out = []
    for raw in journal_json.splitlines():
        try:
            entry = json.loads(raw)
        except ValueError:
            continue
        msg = entry.get("MESSAGE", "")
        if isinstance(msg, list):  # journald sends lines with control chars (colours) as a list of bytes
            msg = bytes(msg).decode("utf-8", "replace")
        line = ANSI.sub("", str(msg)).strip()
        if not line or (contains and contains.lower() not in line.lower()):
            continue
        ts = datetime.fromtimestamp(int(entry["__REALTIME_TIMESTAMP"]) / 1e6, timezone.utc)
        out.append({"source": source, "time": ts.isoformat(timespec="milliseconds"), "line": line})
    return out[-limit:]


def main() -> int:
    p = argparse.ArgumentParser(description="Read one log of the deployed network.")
    p.add_argument("source")
    p.add_argument("--contains")
    p.add_argument("--since", default="deploy", help="'deploy' (current run) or minutes")
    p.add_argument("--limit", type=int, default=50)
    a = p.parse_args()

    try:
        unit = unit_for(a.source)
        validate_since(a.since)
        cmd = journal_cmd(unit, a.since)
    except ValueError as e:
        print(json.dumps({"error": str(e)}))
        return 2
    limit = max(1, min(a.limit, MAX_LIMIT))

    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:  # a failed read is not "no lines"
        print(json.dumps({"error": f"journalctl failed: {r.stderr.strip()}"}))
        return 2
    print(json.dumps(pick(r.stdout, a.source, a.contains, limit), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
