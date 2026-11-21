"""Read-only tools the diagnosis agent can call on a deployed network.

Each tool runs one fixed command on the VM over ssh and returns plain data.
The agent never sends its own commands.
"""

import json
import subprocess

SSH_USER = "atnoguser"  # same user deploy() uses
SSH_TIMEOUT = 30  # seconds for the whole command


def _ssh(host: str, command: str) -> tuple[int, str]:
    """Run a command on the VM; returns (exit code, stdout). Raises OSError if ssh can't connect."""
    p = subprocess.run(
        ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", f"{SSH_USER}@{host}", command],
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
