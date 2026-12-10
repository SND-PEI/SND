"""Operator-only live acceptance runner. No fixtures, fault injection or automatic repairs."""
import argparse
import asyncio
import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from pydantic import ValidationError
from shared.models.diagnosis import DiagnosisRequest
from worker.config_generator.derive import derive
from worker.config_generator.render import render, EXPECTED, vm_count
from worker.deployment import agent_tools
from worker.deployment.settings import ssh_key
from worker.planner.client import SkynetClient, SkynetSettings, PlannerError
from .agent import DiagnosisAgent
from .evidence import _bounded, _scrub
from .iperf import IperfQuery, authorize
from .session import DiagnosisSession
from .presentation import report_text, network_assessment

CASES = ('healthy', 'service_failure', 'missing_session', 'icmp_blocked', 'iperf_unavailable', 'interrupted', 'recovered')
CHECKER = Path(__file__).resolve().parents[2] / 'infrastructure/ansible/roles/check/files/snd_check.py'


def local_preflight(request=None, *, with_model=False):
    reasons = []
    if request is None:
        reasons.append('deployment_request_missing')
    if request is not None:
        try:
            vm_count(request.spec)
        except ValueError:
            reasons.append('unsupported_vm_layout')
    key = ssh_key()
    if key and not Path(key).is_file():
        reasons.append('configured_ssh_key_missing')
    model = None
    try:
        settings = SkynetSettings.from_env()
        model = os.getenv('DIAGNOSIS_MODEL', '').strip() or settings.model
    except PlannerError:
        if with_model:
            reasons.append('skynet_configuration_missing_or_invalid')
    return dict(status='blocked' if reasons else 'ready', reasons=reasons,
                request_available=request is not None, ssh_key_configured=bool(key),
                model_configured=model is not None, model_requested=with_model, model=model)


def select_pair(request, selection=None):
    if selection is not None:
        query = IperfQuery.model_validate(selection, strict=True)
    else:
        derived = derive(request.spec)
        candidates = [(d.name, [ue.imsi for ue in derived.ues if d.name in ue.dnns]) for d in derived.dnns]
        dnn, members = next(((d, ids) for d, ids in candidates if len(ids) >= 2), (None, []))
        if dnn is None:
            raise ValueError('live acceptance needs two deployed UEs in one DNN')
        query = IperfQuery(dnn=dnn, source_imsi=members[0], destination_imsi=members[1])
    authorize(request, query)
    return {k: getattr(query, k) for k in ('dnn', 'source_imsi', 'destination_imsi')}


def _version():
    try:
        return subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=CHECKER.parents[5],
                              capture_output=True, text=True, timeout=2, check=True).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None


async def snapshots(request):
    records = []
    for vm in request.failure.vms:
        raw = _bounded(await asyncio.to_thread(agent_tools.get_diagnosis_runtime, vm.model_dump(mode='json')))
        records.append(dict(role=vm.role, vmid=vm.vmid, observation=raw))
    return records


def runtime_gate(request, records):
    """Never generate traffic against an outdated checker or mismatched deployed spec."""
    checker_hash = hashlib.sha256(CHECKER.read_bytes()).hexdigest()
    expected_hash = hashlib.sha256(render(request.spec)[EXPECTED].encode()).hexdigest()
    roles = {'all'} if len(request.spec.virtual_machines) == 1 else {'core', 'gnb', 'ue'}
    if {r['role'] for r in records} != roles:
        return ['incomplete_vm_layout']
    errors = []
    for record in records:
        raw, role = record['observation'], record['role']
        if not isinstance(raw, dict) or raw.get('schema_version') != '1.0' or 'error' in raw:
            errors.append(f'{role}:runtime_info_unavailable')
            continue
        if raw.get('checker_sha256') != checker_hash:
            errors.append(f'{role}:checker_version_mismatch')
        if raw.get('expected_sha256') != expected_hash:
            errors.append(f'{role}:deployed_spec_mismatch')
        if role in ('all', 'ue'):
            if not isinstance(raw.get('versions'), dict) or not raw['versions'].get('iperf3'):
                errors.append(f'{role}:iperf3_not_installed')
            if raw.get('iperf_lock_busy') is not False or not isinstance(raw.get('iperf_processes'), list):
                errors.append(f'{role}:iperf_state_unavailable_or_busy')
    return errors


def cleanup_observation(before, after):
    issues = []
    for record in after:
        if record['role'] not in ('all', 'ue'):
            continue
        prior = next((r['observation'] for r in before if r['vmid'] == record['vmid']), {})
        current = record['observation']
        try:
            old = {(p['pid'], p['start_ticks'], p['net_namespace']) for p in prior['iperf_processes']}
            new = {(p['pid'], p['start_ticks'], p['net_namespace']) for p in current['iperf_processes']}
            if current['iperf_lock_busy'] is not False or new - old:
                issues.append('new_iperf_processes_or_busy_lock')
        except (KeyError, TypeError):
            issues.append('cleanup_observation_unavailable')
    if not any(r['role'] in ('all', 'ue') for r in after):
        issues.append('ue_runtime_observation_missing')
    return dict(status='review_required' if issues else 'no_new_processes_observed', issues=sorted(set(issues)))


def expectation(case, evidence):
    if case == 'interrupted':
        return 'not_evaluated'  # The operator must interrupt a real in-flight probe and review cleanup.
    checks = [e for e in evidence if e.tool == 'get_checks']
    peer_checks = [check for item in checks if isinstance(item.output, dict)
                   for check in item.output.get('checks', []) if isinstance(check, dict)]
    iperfs = [e for e in evidence if e.tool == 'iperf']
    status = lambda item: item.result.status if item.result else 'unavailable'
    if case in ('healthy', 'recovered'):
        met = bool(checks) and len(iperfs) == 2 and all(status(e) == 'pass' for e in checks + iperfs)
    elif case == 'service_failure':
        met = any(status(e) == 'fail' for e in checks)
    elif case == 'icmp_blocked':
        met = any(c.get('name') == 'ue_peer_ping' and c.get('passed') is False for c in peer_checks)
    elif case == 'missing_session':
        met = (any(c.get('name') == 'ue_peer_coverage' and c.get('passed') is False for c in peer_checks)
               or any(status(e) in ('partial', 'unavailable') for e in checks)) and any(status(e) == 'unavailable' for e in iperfs)
    else:
        met = len(iperfs) == 2 and all(status(e) == 'unavailable' for e in iperfs)
    return 'met' if met else 'unmet'


async def validate(request, *, case='healthy', with_model=False, selection=None, progress=None):
    progress = progress or (lambda stage: None)
    report = dict(schema_version='1.0', recorded_at=datetime.now(timezone.utc).isoformat(), git_commit=_version(),
                  case=case, status='blocked', acceptance='pending_live_execution_and_manual_review',
                  preflight=local_preflight(request, with_model=with_model), evidence=[], model_result=None)
    if report['preflight']['status'] != 'ready':
        return report
    try:
        pair = select_pair(request, selection)
    except ValueError:
        report['preflight']['reasons'].append('invalid_pair_or_fewer_than_two_same_dnn_ues')
        report['preflight']['status'] = 'blocked'
        return report
    report['deployment'] = dict(deployment_id=str(request.deployment_id), spec_id=str(request.spec_id),
                                spec_version=request.spec_version, vm_count=len(request.spec.virtual_machines))
    report['selection'] = pair
    session = DiagnosisSession(request, allow_active_probes=True)
    progress('runtime_before')
    before = await snapshots(request)
    report['runtime_before'] = before
    gate = runtime_gate(request, before)
    # Deliberately unavailable iperf is a fault case, not a bypass for checker/spec checks.
    if case == 'iperf_unavailable':
        gate = [reason for reason in gate if not reason.endswith(':iperf3_not_installed')]
    if gate:
        report['preflight'].update(status='blocked', reasons=gate)
        return report
    try:
        async with asyncio.timeout(300):
            progress('initial_checks')
            await session.start()
            progress('logs')
            await session.execute('logs__read_logs', {'source': 'amf'})
            for protocol in ('tcp', 'udp'):
                progress('iperf_' + protocol)
                await session.execute('iperf__run', pair | dict(protocol=protocol))
        report['status'] = 'observed'
        report['expectation'] = expectation(case, session.evidence)
        if with_model:
            progress('model')
            settings = SkynetSettings.from_env()
            model = os.getenv('DIAGNOSIS_MODEL', '').strip()
            if model:
                settings = SkynetSettings.model_validate(settings.model_dump() | dict(model=model))
            # Independent production agent pass: no fabricated/replayed tool results.
            result = await DiagnosisAgent(SkynetClient(settings), allow_active_probes=True).run(request)
            report['model_result'] = result.model_dump(mode='json')
    except TimeoutError:
        report.update(status='incomplete', expectation='not_evaluated')
        progress('waiting_for_probe_shutdown')
        await asyncio.sleep(agent_tools.SSH_TIMEOUT + 2)
    except (RuntimeError, ValueError):
        report.update(status='incomplete', expectation='not_evaluated')
    except asyncio.CancelledError:
        report.update(status='interrupted', expectation='not_evaluated')
        # SSH threads cannot be forcibly cancelled. Independent remote watchdogs bound them.
        progress('waiting_for_probe_shutdown')
        await asyncio.sleep(agent_tools.SSH_TIMEOUT + 2)
    finally:
        report['evidence'] = [e.model_dump(mode='json') for e in session.evidence]
        report['observed_health'] = (session.health if report['status'] == 'observed' or session.health == 'unhealthy'
                                     else 'unknown')
        progress('runtime_after')
        after = await snapshots(request)
        report['runtime_after'] = after
        report['cleanup'] = cleanup_observation(before, after)
    report['acceptance'] = 'pending_manual_review'
    return report


def save_report(path, report):
    payload = json.dumps(_scrub(report), ensure_ascii=False, indent=2, allow_nan=False) + '\n'
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    # Never overwrite observations or follow a pre-existing output symlink.
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as stream:
        stream.write(payload)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--request', type=Path, help='Actual deployment DiagnosisRequest, required except preflight')
    parser.add_argument('--output', type=Path, required=True, help='New private report JSON; never overwritten')
    parser.add_argument('--env-file', type=Path, default=Path(__file__).resolve().parents[2] / '.env')
    parser.add_argument('--preflight', action='store_true', help='Local configuration checks only; no SSH or model calls')
    parser.add_argument('--model', action='store_true', help='Also run an independent real Skynet agent assessment')
    parser.add_argument('--pair', nargs=3, metavar=('DNN', 'SOURCE_IMSI', 'DESTINATION_IMSI'),
                        help='Optional explicit pair from the deployed spec; default is first same-DNN pair')
    parser.add_argument('--case', choices=CASES, default='healthy', help='Operator-prepared condition; no faults are injected')
    args = parser.parse_args(argv)
    if not args.preflight and not args.request:
        parser.error('--request is required for live execution')
    try:
        if args.output.exists() or args.output.is_symlink():
            raise FileExistsError('report already exists')
        if args.env_file.is_file():
            load_dotenv(args.env_file, override=False)
        request = None
        if args.request:
            if args.request.stat().st_size > 1048576:
                raise ValueError('request too large')
            request = DiagnosisRequest.model_validate_json(args.request.read_text())
        selection = dict(zip(('dnn', 'source_imsi', 'destination_imsi'), args.pair)) if args.pair else None
        if request is not None:
            select_pair(request, selection)
        report = (dict(schema_version='1.0', status='not_run', acceptance='pending_live_execution_and_manual_review',
                       preflight=local_preflight(request, with_model=args.model)) if args.preflight else
                  asyncio.run(validate(request, case=args.case, with_model=args.model, selection=selection,
                                       progress=lambda stage: print('Live validation: ' + stage, file=sys.stderr, flush=True))))
        report['summary'] = network_assessment(report)
        save_report(args.output, report)
    except (OSError, ValueError, ValidationError, PlannerError):
        print('Live validation could not run or save its report; check local inputs and configuration.')
        return 2
    except KeyboardInterrupt:
        return 130
    print(report_text(report))
    print(f'Full JSON report: {args.output}')
    if args.preflight:
        return 0 if report['preflight']['status'] == 'ready' else 2
    if report['status'] == 'interrupted':
        return 130
    return 0 if report['status'] == 'observed' and report.get('expectation') == 'met' and report['cleanup']['status'] == 'no_new_processes_observed' else 2


if __name__ == '__main__':
    raise SystemExit(main())
