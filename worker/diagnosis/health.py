"""Deterministic health scoped to fresh executed observations, never LLM assertions."""
from shared.models.diagnosis import DiagnosisRequest


def observed_health(request: DiagnosisRequest, evidence) -> str:
    checks, probes = {}, {}
    for item in evidence:
        if item.tool == 'get_checks':
            checks[item.vm_role] = item.output
        elif item.tool == 'iperf':
            # Keep distinct scopes: success for a second pair cannot erase the first pair's failure.
            key = (item.tool, item.source) if item.source else (
                item.tool, tuple(item.result.targets) if item.result else (),
                item.output.get('protocol') if isinstance(item.output, dict) else None)
            probes[key] = item
    reports = list(checks.values())
    latest_checks = {item.vm_role: item for item in evidence if item.tool == 'get_checks'}
    if any(item.result and item.result.status == 'fail' for item in latest_checks.values()):
        return 'unhealthy'
    if any(isinstance(r, dict) and isinstance(r.get('checks'), list) and
           any(isinstance(c, dict) and c.get('passed') is False and c.get('name') != 'ue_peer_coverage'
               for c in r['checks']) for r in reports):
        return 'unhealthy'
    if any(p.result and p.result.status == 'fail' for p in probes.values()):
        return 'unhealthy'
    expected_roles = {'all'} if len(request.spec.virtual_machines) == 1 else {'core', 'gnb', 'ue'}
    if len(request.spec.virtual_machines) not in (1, 3) or set(checks) != expected_roles:
        return 'unknown'
    if any(not isinstance(r, dict) or r.get('ok') is not True or not r.get('checks')
           or r.get('error_lines') or any(c.get('passed') is not True for c in r['checks']) for r in reports):
        return 'unknown'
    if any(item.result and item.result.status != 'pass' for item in latest_checks.values()):
        return 'unknown'
    if any(p.result is None or p.result.status not in ('pass', 'not_applicable') for p in probes.values()):
        return 'unknown'
    dnns = {d for group in request.spec.ue_groups if not request.spec.is_refused(group) for d in group.dnn_names}
    coverage = {c.get('target') for report in reports for c in report['checks']
                if c.get('name') == 'ue_peer_coverage' and c.get('passed') is True}
    if coverage != dnns:
        return 'unknown'
    # iperf pass means measurement completed; these are not performance acceptance criteria.
    return 'healthy'
