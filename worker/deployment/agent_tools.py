"""Read-only tools the diagnosis agent can call on a deployed network.

Each tool runs one fixed command on the VM over ssh and returns plain data.
The agent never sends its own commands.
"""

import json
import os
import shlex
import subprocess

SSH_USER = "atnoguser"  # same user deploy() uses
SSH_TIMEOUT = 30  # seconds for the whole command


def _ssh(host: str, command: str) -> tuple[int, str]:
    """Run a command on the VM; returns (exit code, stdout). Raises OSError if ssh can't connect."""
    # SND's key from the environment, not a tool argument: the agent must not choose keys.
    key = ["-i", os.environ["SND_SSH_KEY"]] if os.environ.get("SND_SSH_KEY") else []
    p = subprocess.run(
        ["ssh", *key, "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
         # fresh clones reuse IPs with new host keys: don't check or store them (as Ansible does)
         "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null",
         f"{SSH_USER}@{host}", command],
        capture_output=True, text=True, timeout=SSH_TIMEOUT,
    )
    if p.returncode == 255:  # ssh's own error code: connection or login failed
        raise OSError(p.stderr.strip() or "ssh failed")
    return p.returncode, p.stdout


def get_checks(host: str) -> dict:
    """Run snd-check on the VM now. Same shape as snd-check: {ok, checks, error_lines}."""
    try:
        _, out = _ssh(host, "sudo snd-check --timeout 5")
        return json.loads(out)
    except (OSError, subprocess.TimeoutExpired, ValueError) as e:
        return {"ok": False, "checks": [], "error_lines": [f"could not run snd-check on {host}: {e}"]}


def read_logs(host: str, source: str, contains: str | None = None,
              since: str = "deploy", limit: int = 50) -> list[dict] | dict:
    """Read one log on the VM, like a safe grep. source: a core NF (amf, smf, ...), gnb or ue:<group>.

    Returns [{source, time, line}], or {"error": ...} if the source is unknown or the VM can't be reached.
    """
    cmd = ["sudo", "snd-logs", source, "--since", str(since), "--limit", str(limit)]
    if contains:
        cmd += ["--contains", contains]
    try:
        _, out = _ssh(host, shlex.join(cmd))  # every value quoted: the agent can't add shell commands
        return json.loads(out)
    except (OSError, subprocess.TimeoutExpired, ValueError) as e:
        return {"error": f"could not read logs on {host}: {e}"}
