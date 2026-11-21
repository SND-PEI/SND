#!/usr/bin/env python3
"""snd-logs: read one log of the deployed network, like a safe grep.

  snd-logs <source> [--contains TEXT] [--since deploy|MINUTES] [--limit N]

source: a core NF (amf, smf, upf, ...), gnb, or ue:<group>.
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
GROUP = re.compile(r"^[a-z0-9-]+$")


def unit_for(source: str) -> str:
    """Log source -> systemd unit. Only known sources: the caller can't name any unit."""
    if source in NFS:
        return f"open5gs-{source}d"
    if source == "gnb":
        return "snd-gnb"
    if source.startswith("ue:") and GROUP.match(source[3:]):
        return f"snd-ue@{source[3:]}"
    raise ValueError(f"unknown source {source!r}; use one of {', '.join(NFS)}, gnb, ue:<group>")


def journal_cmd(unit: str, since: str) -> list[str]:
    cmd = ["journalctl", "-u", unit, "-o", "json", "--no-pager"]
    if since == "deploy":
        # only the unit's current run (every deploy restarts it)
        inv = subprocess.run(["systemctl", "show", unit, "-p", "InvocationID", "--value"],
                             capture_output=True, text=True).stdout.strip()
        return ["journalctl", f"_SYSTEMD_INVOCATION_ID={inv}", "-o", "json", "--no-pager"] if inv else cmd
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
        if a.since != "deploy" and not a.since.isdigit():
            raise ValueError("--since must be 'deploy' or a number of minutes")
    except ValueError as e:
        print(json.dumps({"error": str(e)}))
        return 2
    limit = max(1, min(a.limit, MAX_LIMIT))

    r = subprocess.run(journal_cmd(unit, a.since), capture_output=True, text=True)
    print(json.dumps(pick(r.stdout, a.source, a.contains, limit), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
