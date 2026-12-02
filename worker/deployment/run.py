"""One deploy from start to end: new VM on Proxmox (or an existing SND VM) -> deploy the spec on it -> result.

The VM is kept whatever the result: a working network belongs to the user, a broken one
is left for the agent to diagnose. Whoever ends that (user stop, agent gives up) calls delete_vm.
"""

from shared.models.statuses import DeploymentPhase as Phase
from worker.config_generator.render import render
from worker.deployment.deploy import deploy
from worker.deployment.proxmox import create_vm, vm_ip
from worker.deployment.settings import ssh_key as snd_ssh_key

CREATE_STEP = "Create VM"
FIND_STEP = "Find VM"


def run_deployment(spec, deployment_id, on_step=None, vmid: int | None = None) -> dict:
    """Returns {status, failed_step, checks, error_lines, vmid, ip}; vmid/ip are None if no VM was found or made.

    deployment_id: the Backend's id for this deployment; the VM is named snd-<deployment_id>.
    vmid: deploy again on this deployment's existing VM (e.g. after a fix) instead of creating one.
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
    vm_step = FIND_STEP if vmid is not None else CREATE_STEP

    step(Phase.VMS.value, "running")
    try:
        if vmid is not None:
            ip = vm_ip(vmid, deployment_id)
        else:
            vmid, ip = create_vm(deployment_id, ssh_key=ssh_key)
    except Exception as e:
        step(Phase.VMS.value, "failed")
        return {"status": "deploy_failed", "failed_step": vm_step, "checks": [],
                "error_lines": [str(e), *getattr(e, "__notes__", [])], "vmid": vmid, "ip": None}

    # From here a VM exists: always return its vmid, or nobody can delete it.
    try:
        step(Phase.VMS.value, "succeeded")
        result = vars(deploy(spec, hosts={"core": ip, "gnb": ip, "ue": ip}, on_step=on_step, ssh_key=ssh_key))
    except Exception as e:
        result = {"status": "deploy_failed", "failed_step": "Deploy", "checks": [], "error_lines": [str(e)]}
    return {**result, "vmid": vmid, "ip": ip}
