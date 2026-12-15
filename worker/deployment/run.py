"""One deploy from start to end: new VMs on Proxmox (or existing SND VMs) -> deploy the spec on them -> result.

The VMs are kept whatever the result: a working network belongs to the user, a broken one
is left for the agent to diagnose. Whoever ends that (user stop, agent gives up) calls delete_vm on each.
"""

from shared.models.statuses import DeploymentPhase as Phase
from worker.config_generator.render import render, vm_count
from worker.deployment.deploy import ROLES, deploy
from worker.deployment.proxmox import create_vm, delete_vm, vm_ip
from worker.deployment.settings import ssh_key as snd_ssh_key

CREATE_STEP = "Create VM"
FIND_STEP = "Find VM"


def _vm_ids(spec, deployment_id) -> dict[str, str]:
    """Role -> the id in the VM's name: snd-<id> on one VM, snd-<id>-core / -gnb / -ue on three."""
    if vm_count(spec) == 1:
        return {"all": str(deployment_id)}
    return {role: f"{deployment_id}-{role}" for role in ROLES}


def run_deployment(spec, deployment_id, on_step=None, vms: list[dict] | None = None) -> dict:
    """Returns {status, failed_step, checks, error_lines, vms}; vms = [{role, vmid, ip}], one entry per VM
    (role "all" on one VM, "core" / "gnb" / "ue" on three); empty if no VM was found or made.

    deployment_id: the Backend's id for this deployment; it names the VMs.
    vms: deploy again on this deployment's existing VMs (the list returned before, e.g. after a fix).
    on_step(phase, status) for the phases "validate" and "vms", then deploy()'s phases.
    """
    step = on_step or (lambda *_: None)
    step(Phase.VALIDATE.value, "running")
    try:
        render(spec)  # raises on specs we can't deploy, before a VM exists
    except Exception:
        step(Phase.VALIDATE.value, "failed")
        raise
    step(Phase.VALIDATE.value, "succeeded")
    ssh_key = snd_ssh_key()
    ids = _vm_ids(spec, deployment_id)

    step(Phase.VMS.value, "running")
    made = []
    try:
        if vms is not None:
            vmids = {vm["role"]: vm["vmid"] for vm in vms}
            if set(vmids) != set(ids):
                raise ValueError(f"vms must have the roles {', '.join(ids)}")
            made = [{"role": r, "vmid": vmids[r], "ip": vm_ip(vmids[r], ids[r])} for r in ids]
        else:
            for role, vm_id in ids.items():  # one after another: clones made at once can get the same vmid
                vmid, ip = create_vm(vm_id, ssh_key=ssh_key)
                made.append({"role": role, "vmid": vmid, "ip": ip})
    except Exception as e:
        step(Phase.VMS.value, "failed")
        lines = [str(e), *getattr(e, "__notes__", [])]
        if vms is None:
            # No network ran on a half-made set: nothing to diagnose, so it goes.
            # A VM that couldn't be deleted is still returned, so the caller can delete it later.
            left = []
            for vm in made:
                try:
                    delete_vm(vm["vmid"], ids[vm["role"]])
                except Exception as cleanup:
                    lines.append(f"could not delete VM {vm['vmid']}: {cleanup}")
                    left.append(vm)
            if hasattr(e, "left_vmid"):  # the VM that failed, when create_vm couldn't delete it either
                left.append({"role": role, "vmid": e.left_vmid, "ip": None})
            made = left
        else:
            made = [{"role": vm["role"], "vmid": vm["vmid"], "ip": None} for vm in vms]  # still the caller's
        return {"status": "deploy_failed", "failed_step": FIND_STEP if vms is not None else CREATE_STEP,
                "checks": [], "error_lines": lines, "vms": made}

    # From here the VMs exist: always return them, or nobody can delete them.
    ips = {vm["role"]: vm["ip"] for vm in made}
    hosts = {role: ips.get(role) or ips["all"] for role in ROLES}
    try:
        step(Phase.VMS.value, "succeeded")
        result = vars(deploy(spec, hosts=hosts, on_step=on_step, ssh_key=ssh_key))
    except Exception as e:
        result = {"status": "deploy_failed", "failed_step": "Deploy", "checks": [], "error_lines": [str(e)]}
    return {**result, "vms": made}
