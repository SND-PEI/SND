"""Read-only tools the diagnosis agent can call on a deployed network.

Each tool runs one fixed command on the VMs over ssh and returns plain data.
The agent never sends its own commands. `vms` is the deployment's list from run_deployment
([{role, vmid, ip}]); the caller fills it from the deployment, never the model.
"""

import json
import shlex
import subprocess

from worker.deployment.deploy import merge_reports
from worker.deployment.settings import ssh_key

SSH_USER = "atnoguser"  # same user deploy() uses
SSH_TIMEOUT = 30  # seconds for the whole command


def _ssh(host: str, command: str) -> tuple[int, str]:
    """Run a command on the VM; returns (exit code, stdout). Raises OSError if ssh can't connect."""
    # SND's key from the worker's settings, not a tool argument: the agent must not choose keys.
    key = ssh_key()
    p = subprocess.run(
        ["ssh", *(["-i", key] if key else []), "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
         # fresh clones reuse IPs with new host keys: don't check or store them (as Ansible does)
         "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null",
         f"{SSH_USER}@{host}", command],
        capture_output=True, text=True, timeout=SSH_TIMEOUT,
    )
    if p.returncode == 255:  # ssh's own error code: connection or login failed
        raise OSError(p.stderr.strip() or "ssh failed")
    return p.returncode, p.stdout


def _checks_on(vm: dict) -> dict:
    """snd-check on one VM, for the parts it runs (role "all" = everything)."""
    roles = "" if vm["role"] == "all" else f" --roles {vm['role']}"
    try:
        _, out = _ssh(vm["ip"], f"sudo snd-check --timeout 5{roles}")
        return json.loads(out)
    except (OSError, subprocess.TimeoutExpired, ValueError) as e:
        return {"ok": False, "checks": [], "error_lines": [f"could not run snd-check on {vm['ip']}: {e}"]}


def get_checks(vms: list[dict]) -> dict:
    """Run snd-check on every VM now. Same shape as snd-check: {ok, checks, error_lines}."""
    return merge_reports([_checks_on(vm) for vm in vms])


def _vm_for(vms: list[dict], source: str) -> dict | None:
    """The VM a log lives on: gnb on the gNB's, ue:<group> on the UEs', every core NF on the core's."""
    role = "gnb" if source == "gnb" else "ue" if source.startswith("ue:") else "core"
    return next((vm for vm in vms if vm["role"] in (role, "all")), None)


def read_logs(vms: list[dict], source: str, contains: str | None = None,
              since: str = "deploy", limit: int = 50) -> list[dict] | dict:
    """Read one log, like a safe grep. source: a core NF (amf, smf, ...), gnb or ue:<group>.

    Returns [{source, time, line}], or {"error": ...} if the source is unknown or the VM can't be reached.
    """
    vm = _vm_for(vms, source)
    if vm is None:
        return {"error": f"no VM runs {source!r} in this deployment"}
    cmd = ["sudo", "snd-logs", source, "--since", str(since), "--limit", str(limit)]
    if contains:
        cmd += ["--contains", contains]
    try:
        _, out = _ssh(vm["ip"], shlex.join(cmd))  # every value quoted: the agent can't add shell commands
        return json.loads(out)
    except (OSError, subprocess.TimeoutExpired, ValueError) as e:
        return {"error": f"could not read logs on {vm['ip']}: {e}"}


def get_ue_connectivity(vms: list[dict]) -> dict:
    """Actual ICMP between dynamically discovered UEs on the UE VM (one/three-VM layout)."""
    vm = next((v for v in vms if v['role'] in ('all', 'ue')), None)
    if vm is None or vm.get('ip') is None:
        return {'error': 'UE VM address unavailable'}
    try:
        code, out = _ssh(vm['ip'], 'sudo snd-check --ue-peers-only')
        if code not in (0, 1):
            return {'error': 'UE connectivity probe unavailable; update snd-check on the VM'}
        return json.loads(out)
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return {'error': 'could not collect UE connectivity'}


def run_ue_ping(vms: list[dict], *, dnn=None, source_imsi=None, destination_imsi=None,
                packets=3, max_pairs=16) -> dict:
    """Fixed measured-ping command on the deployment UE VM; never an arbitrary host."""
    vm = next((v for v in vms if v['role'] in ('all', 'ue')), None)
    if vm is None or vm.get('ip') is None:
        return {'error': 'UE VM address unavailable'}
    command = ['sudo', 'snd-check', '--ping-json', '--packets', str(packets), '--max-pairs', str(max_pairs)]
    for flag, value in (('--dnn', dnn), ('--source-imsi', source_imsi), ('--destination-imsi', destination_imsi)):
        if value is not None:
            command.extend([flag, str(value)])
    try:
        code, out = _ssh(vm['ip'], shlex.join(command))
        if code != 0:
            return {'error': 'measured ping unavailable; verify the installed snd-check version'}
        return json.loads(out)
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return {'error': 'could not collect measured ping'}


def run_ue_iperf(vms: list[dict], **arguments) -> dict:
    """Fixed remote command. Revalidate even direct calls outside the plugin registry."""
    from worker.diagnosis.iperf import IperfQuery
    query = IperfQuery.model_validate(arguments, strict=True)
    vm = next((v for v in vms if v['role'] in ('all', 'ue')), None)
    if vm is None or vm.get('ip') is None:
        return {'error': 'UE VM address unavailable'}
    command = ['sudo', 'timeout', '--signal=TERM', '--kill-after=2', '24', 'snd-check', '--iperf-json']
    for key, value in query.model_dump().items():
        command.extend(['--' + key.replace('_', '-'), str(value)])
    try:
        code, output = _ssh(vm['ip'], shlex.join(command))
        if code != 0 or len(output.encode()) > 16384:
            return {'error': 'iperf unavailable'}
        return json.loads(output)
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return {'error': 'could not collect iperf'}


def get_diagnosis_runtime(vm: dict) -> dict:
    """Operator-only fixed pre/post laboratory observation; never exposed as a model tool."""
    if vm.get('ip') is None:
        return {'error': 'vm_address_unavailable'}
    try:
        code, output = _ssh(vm['ip'], 'sudo snd-check --runtime-info')
        if code != 0 or len(output.encode()) > 16384:
            return {'error': 'runtime_info_unavailable'}
        value = json.loads(output)
        return value if isinstance(value, dict) else {'error': 'invalid_runtime_info'}
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return {'error': 'runtime_info_unavailable'}
