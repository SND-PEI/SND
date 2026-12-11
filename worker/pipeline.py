"""End-to-end CLI: natural-language request -> Planner -> user approval -> deployment on Proxmox.

A local stand-in for the backend flow (planning job -> approval -> deployment job) until the API
runs the Planner and the deployment worker. The Planner stays read-only; only run_deployment
creates VMs, and only after the user approves the proposal.

    python -m worker.pipeline "Rede 5G com 2 UEs" [--with-rag] [--yes] [--delete-after]
    python -m worker.pipeline --spec shared/examples/scenarios/s1.json   # skip the Planner
"""

import argparse
import asyncio
import json
import sys
import uuid
from pathlib import Path

from dotenv import load_dotenv

from shared.models.network_spec import NetworkSpec

ROOT = Path(__file__).resolve().parents[1]


async def plan(request: str, with_rag: bool):
    """Returns the Planner's typed result (proposal, clarification or blocked)."""
    from worker.planner.__main__ import demo_registry
    from worker.planner.agent import PlannerAgent
    from worker.planner.client import SkynetClient, SkynetSettings

    registry = await demo_registry(with_rag)
    agent = PlannerAgent(SkynetClient(SkynetSettings.from_env()), registry)
    return await agent.plan(request)


def _approved(prompt: str) -> bool:
    try:
        return input(f"{prompt} [s/N] ").strip().lower() in {"s", "sim", "y", "yes"}
    except EOFError:
        return False


def _on_step(phase: str, status: str) -> None:
    print(f"  [{phase}] {status}", flush=True)


def deploy(spec: NetworkSpec, delete_after: bool) -> int:
    from worker.deployment.proxmox import delete_vm
    from worker.deployment.run import _vm_ids, run_deployment

    deployment_id = f"e2e-{uuid.uuid4().hex[:8]}"
    print(f"\nDeployment {deployment_id}:", flush=True)
    result = run_deployment(spec, deployment_id, on_step=_on_step)

    print(f"\nStatus: {result['status']}")
    if result.get("failed_step"):
        print(f"Failed step: {result['failed_step']}")
    for line in result.get("error_lines", []):
        print(f"  {line}")
    if result.get("checks"):
        print("Checks:")
        print(json.dumps(result["checks"], indent=2, ensure_ascii=False))
    for vm in result["vms"]:
        print(f"VM {vm['role']}: vmid={vm['vmid']} ip={vm['ip']}")

    ids = _vm_ids(spec, deployment_id)
    if result["vms"] and delete_after:
        for vm in result["vms"]:
            try:
                delete_vm(vm["vmid"], ids[vm["role"]])
                print(f"Deleted VM {vm['vmid']}.")
            except Exception as error:  # keep going: report every VM left behind
                print(f"Could not delete VM {vm['vmid']}: {error}", file=sys.stderr)
    elif result["vms"]:
        print("\nVMs kept. To delete them later:")
        for vm in result["vms"]:
            print(f"  python -c \"from worker.deployment.proxmox import delete_vm; "
                  f"delete_vm({vm['vmid']}, '{ids[vm['role']]}')\"")
    return 0 if result["status"] == "ok" else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="SND end to end: request -> Planner -> approval -> deploy")
    parser.add_argument("request", nargs="?", help="Pedido em linguagem natural")
    parser.add_argument("--spec", type=Path, help="Deploy this NetworkSpec JSON instead of asking the Planner")
    parser.add_argument("--with-rag", action="store_true", help="Give the Planner the RAG plugin")
    parser.add_argument("--yes", action="store_true", help="Approve the proposal without asking")
    parser.add_argument("--delete-after", action="store_true", help="Delete the VMs when the deploy ends")
    args = parser.parse_args()
    if bool(args.request) == bool(args.spec):
        parser.error("indica um pedido ou --spec (só um)")
    load_dotenv(ROOT / ".env", override=False)

    if args.spec:
        spec = NetworkSpec.model_validate_json(args.spec.read_text(encoding="utf-8"))
    else:
        from worker.planner.client import PlannerError
        from worker.planner.plugins import RegistryError
        try:
            result = asyncio.run(plan(args.request, args.with_rag))
        except (PlannerError, RegistryError) as error:
            print(f"Planner: {error}", file=sys.stderr)
            return 1
        if result.status != "proposal":
            print(result.model_dump_json(indent=2))
            return 2
        print(f"Proposta: {result.summary}")
        for assumption in result.assumptions:
            print(f"  - {assumption}")
        spec = result.network_spec

    print("\nNetworkSpec:")
    print(spec.model_dump_json(indent=2))
    if not args.yes and not _approved("\nCriar a(s) VM(s) no Proxmox e fazer o deploy?"):
        print("Cancelado; nada foi criado.")
        return 0
    return deploy(spec, args.delete_after)


if __name__ == "__main__":
    raise SystemExit(main())
