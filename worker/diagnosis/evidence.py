"""Bounded, read-only evidence session for one trusted deployment snapshot."""

import json
import re
import subprocess
from typing import Annotated

from pydantic import Field, StrictInt, field_validator

from shared.models.diagnosis import DiagnosisEvidence, DiagnosisRequest, DiagnosticTestResult, Text
from shared.models.network_spec import ContractModel
from worker.deployment import agent_tools
from infrastructure.ansible.roles.check.files.snd_logs import NFS, validate_since

MAX_CALLS = 12
MAX_OUTPUT_BYTES = 16_384
MAX_ITEMS = 100
CORE_SOURCES = frozenset(NFS)
SECRET_KEY = re.compile(r'password|passwd|secret|token|authorization|private.?key|(^|_)(ki|opc|op)($|_)', re.I)
SECRET_VALUE = re.compile(
    r"(?i)\b(password|passwd|secret|token|api[_-]?key|ki|opc)\b[\"']?\s*[:=]\s*"
    r"(?:\"[^\"]*\"|'[^']*'|[^\s,;\"'}]+)")
BEARER = re.compile(r'(?i)\bBearer\s+[^\s,;"\x27]+')
PEM = re.compile(r'-----BEGIN [^-]*PRIVATE KEY-----.*?-----END [^-]*PRIVATE KEY-----', re.S)


def _compact_logs(lines):
    """Prefer the newest complete entries, returning them oldest first."""
    lines = _scrub(lines)
    def size(value):
        return len(json.dumps(value, ensure_ascii=False, allow_nan=False).encode('utf-8'))
    if size(lines) <= MAX_OUTPUT_BYTES:
        return lines
    result = dict(lines=[], truncated=True, total_lines=len(lines), omitted_lines=len(lines))
    for line in reversed(lines):
        result['lines'].append(line)
        if size(result) > MAX_OUTPUT_BYTES:
            result['lines'].pop()
            continue
        result['omitted_lines'] -= 1
    result['lines'].reverse()
    return result



class LogQuery(ContractModel):
    source: Text
    since: str = "deploy"

    @field_validator("since")
    @classmethod
    def valid_since(cls, value):
        return validate_since(value)

    contains: Annotated[str, Field(max_length=200)] | None = None
    limit: Annotated[StrictInt, Field(ge=1, le=MAX_ITEMS)] = 50


def _scrub(value):
    if isinstance(value, dict):
        return {key: '[REDACTED]' if SECRET_KEY.search(key) else _scrub(item)
                for key, item in value.items()}
    if isinstance(value, list):
        return [_scrub(item) for item in value]
    if isinstance(value, str):
        return BEARER.sub('Bearer [REDACTED]', SECRET_VALUE.sub(r'\1=[REDACTED]', PEM.sub('[REDACTED]', value)))
    return value


def _bounded(value):
    """Never return a partial JSON object that could masquerade as complete evidence."""
    try:
        raw = json.dumps(value, ensure_ascii=False, allow_nan=False)
        if len(raw.encode('utf-8')) > MAX_OUTPUT_BYTES:
            return {'error': 'output_limit_exceeded'}
        scrubbed = _scrub(value)
        if len(json.dumps(scrubbed, ensure_ascii=False).encode('utf-8')) > MAX_OUTPUT_BYTES:
            return {'error': 'output_limit_exceeded'}
        return scrubbed
    except (TypeError, ValueError, RecursionError):
        return {'error': 'invalid_tool_output'}


def _compact_checks(report):
    """Keep bounded check details, exact aggregate counts and explicit omissions.

    This is lossy detail aggregation, not partial execution: `ok` and counts
    describe the entire validated report. Failures and sample coverage precede
    successful ping examples; individual entries are never silently truncated.
    """
    report = _scrub({key: report[key] for key in ('ok', 'checks', 'error_lines')})
    def size(value):
        return len(json.dumps(value, ensure_ascii=False, allow_nan=False).encode('utf-8'))
    checks, errors = report['checks'], report['error_lines']
    if len(checks) <= MAX_ITEMS and len(errors) <= MAX_ITEMS and size(report) <= MAX_OUTPUT_BYTES:
        return report
    failed = sum(not c['passed'] for c in checks)
    summary = dict(total_checks=len(checks), passed_checks=len(checks)-failed, failed_checks=failed,
                   failed_tests=sum(not c['passed'] and c.get('name') != 'ue_peer_coverage' for c in checks),
                   total_error_lines=len(errors), omitted_checks=len(checks), omitted_passed=len(checks)-failed,
                   omitted_failed=failed, omitted_error_lines=len(errors), details_complete=False)
    # Group counts preserve the kinds of failures even if not all targets fit.
    groups = {}
    for check in checks:
        name = check.get('name', 'unnamed')
        if not isinstance(name, str):
            name = 'unnamed'
        if name not in groups and len(groups) >= MAX_ITEMS:
            summary['group_details_omitted'] = True
            continue
        counts = groups.setdefault(name, dict(passed=0, failed=0))
        counts['passed' if check['passed'] else 'failed'] += 1
    summary['by_check'] = groups
    result = dict(ok=report['ok'], checks=[], error_lines=[], report_summary=summary)
    if size(result) > MAX_OUTPUT_BYTES:
        del summary['by_check']
        summary['group_details_omitted'] = True
    ordered = sorted(checks, key=lambda c: (c['passed'], c.get('name') != 'ue_peer_coverage',
                                           c.get('name') not in ('ping', 'isolated', 'ue_peer_ping')))
    for check in ordered:
        if len(result['checks']) >= MAX_ITEMS:
            break
        result['checks'].append(check)
        if size(result) > MAX_OUTPUT_BYTES:
            result['checks'].pop()
            continue
        summary['omitted_checks'] -= 1
        summary['omitted_passed' if check['passed'] else 'omitted_failed'] -= 1
    for line in errors:
        if len(result['error_lines']) >= MAX_ITEMS:
            break
        result['error_lines'].append(line)
        if size(result) > MAX_OUTPUT_BYTES:
            result['error_lines'].pop()
            continue
        summary['omitted_error_lines'] -= 1
    return result


def _normalise(tool, output) -> DiagnosticTestResult:
    if tool == 'deployment_result':
        return DiagnosticTestResult(status='not_run', detail='Previous deployment observation; not a fresh probe')
    if isinstance(output, dict) and 'error' in output:
        return DiagnosticTestResult(status='unavailable', detail='Tool observation unavailable')
    if tool == 'read_logs' and (isinstance(output, list) or isinstance(output, dict) and 'lines' in output):
        return DiagnosticTestResult(status='not_run', detail='Log observation collected; this is not a health test')
    if isinstance(output, dict) and isinstance(output.get('checks'), list):
        checks = output['checks']
        targets = sorted({c['target'] for c in checks if isinstance(c, dict) and isinstance(c.get('target'), str) and c['target'].strip()})
        summary = output.get('report_summary', {})
        if summary.get('failed_tests', 0):
            status, detail = 'fail', 'Measured failures retained or counted in the report summary'
        elif summary.get('total_error_lines', 0):
            status, detail = 'unavailable', 'Some observations could not be collected; see report summary'
        elif summary.get('failed_checks', 0):
            status, detail = 'partial', 'Requested sample coverage was not completed'
        elif not checks:
            status, detail = 'unavailable', 'No checks were returned'
        elif any(c.get('passed') is False and c.get('name') != 'ue_peer_coverage' for c in checks):
            status, detail = 'fail', 'One or more measured checks failed'
        elif output.get('error_lines'):
            status, detail = 'unavailable', 'Some observations could not be collected'
        elif any(c.get('passed') is False for c in checks):
            status, detail = 'partial', 'Requested coverage was not completed'
        elif output.get('ok') is not True:
            status, detail = 'unavailable', 'Report did not establish a successful observation'
        else:
            status, detail = 'pass', 'Returned checks passed; see output for actual coverage'
        return DiagnosticTestResult(status=status, targets=targets, detail=detail)
    return DiagnosticTestResult(status='unavailable', detail='No usable tool observation')


class EvidenceCollector:
    """Caller supplies an owned request; the model can choose only a log query.

    One instance per diagnosis attempt, used sequentially. Every attempted remote
    call consumes budget, including failed calls. Rejected queries do not use SSH.
    """

    def __init__(self, request: DiagnosisRequest):
        # Copy to prevent later caller/model mutation from changing trusted targets.
        self._request = DiagnosisRequest.model_validate_json(request.model_dump_json())
        self._vms = [vm.model_dump(mode='json') for vm in self._request.failure.vms]
        self._calls = 0
        self._evidence: list[DiagnosisEvidence] = []
        self._record('deployment_result', self._request.failure.model_dump(mode='json'))

    @property
    def evidence(self) -> list[DiagnosisEvidence]:
        return [item.model_copy(deep=True) for item in self._evidence]

    @property
    def remaining_calls(self) -> int:
        return MAX_CALLS - self._calls

    def _record(self, tool, output, role=None, source=None, *, result=None):
        output = _bounded(output)
        item = DiagnosisEvidence(id=f'e{len(self._evidence) + 1}', tool=tool,
                                 vm_role=role, source=source, output=output, result=result if result is not None else _normalise(tool, output))
        self._evidence.append(item)
        return item.model_copy(deep=True)

    def _consume(self):
        if not self.remaining_calls:
            raise RuntimeError('evidence call budget exhausted')
        self._calls += 1

    def checks(self) -> list[DiagnosisEvidence]:
        """Keep one report per VM, so a connection failure does not hide other VMs."""
        # Reserve enough budget before doing any work, avoiding partial batches.
        if len(self._vms) > self.remaining_calls:
            raise RuntimeError('insufficient evidence call budget for checks')
        out = []
        for vm in self._vms:
            self._consume()
            if vm['ip'] is None:
                report = {'error': 'vm_address_unavailable'}
            else:
                try:
                    report = agent_tools.get_checks([dict(vm)])
                    if (not isinstance(report, dict) or type(report.get('ok')) is not bool
                            or not isinstance(report.get('checks'), list)
                            or not isinstance(report.get('error_lines'), list)
                            or any(not isinstance(c, dict) or type(c.get('passed')) is not bool
                                   for c in report['checks'])
                            or any(not isinstance(line, str) for line in report['error_lines'])):
                        report = {'error': 'invalid_tool_output'}
                    elif report['ok'] and (report['error_lines'] or any(not c['passed'] for c in report['checks'])):
                        report = {'error': 'invalid_tool_output'}
                    else:
                        report = _compact_checks(report)
                except (OSError, subprocess.TimeoutExpired, ValueError, TypeError, KeyError, RecursionError):
                    report = {'error': 'checks_unavailable'}
            out.append(self._record('get_checks', report, vm['role']))
        return out

    def logs(self, query: LogQuery) -> DiagnosisEvidence:
        query = LogQuery.model_validate(query.model_dump())
        allowed = CORE_SOURCES | {'gnb'} | {f'ue:{g.id}' for g in self._request.spec.ue_groups}
        if query.source not in allowed:
            raise ValueError('log source is not part of this deployment')
        role = 'gnb' if query.source == 'gnb' else 'ue' if query.source.startswith('ue:') else 'core'
        vm = agent_tools._vm_for(self._vms, query.source)
        self._consume()
        if vm is None or vm['ip'] is None:
            result = {'error': 'vm_address_unavailable'}
        else:
            try:
                result = agent_tools.read_logs([dict(vm)], query.source, contains=query.contains,
                                               since=query.since, limit=query.limit)
                if isinstance(result, list):
                    if len(result) > query.limit:
                        result = {'error': 'output_limit_exceeded'}
                    elif any(not isinstance(line, dict) or line.get('source') != query.source
                             or not isinstance(line.get('time'), str)
                             or not isinstance(line.get('line'), str) for line in result):
                        result = {'error': 'invalid_tool_output'}
                elif not (isinstance(result, dict) and isinstance(result.get('error'), str)):
                    result = {'error': 'invalid_tool_output'}
            except (OSError, subprocess.TimeoutExpired, ValueError, TypeError, KeyError):
                result = {'error': 'logs_unavailable'}
        if isinstance(result, list):
            result = _compact_logs(result)
        return self._record('read_logs', result, vm['role'] if vm else role, query.source)


    def iperf(self, query) -> DiagnosisEvidence:
        from .iperf import IperfQuery, authorize, validate_report
        query = IperfQuery.model_validate(query.model_dump(), strict=True)
        authorize(self._request, query)  # Reject foreign targets before any remote attempt.
        self._consume()
        vm = next((v for v in self._vms if v['role'] in ('all', 'ue')), None)
        normalized = None
        if vm is None or vm['ip'] is None:
            output = {'error': 'vm_address_unavailable'}
        else:
            try:
                output = _bounded(agent_tools.run_ue_iperf([dict(vm)], **query.model_dump()))
                if isinstance(output, dict) and 'error' in output:
                    output = {'error': 'iperf_unavailable'}
                else:
                    output, normalized = validate_report(self._request, query, output)
            except (OSError, subprocess.TimeoutExpired, ValueError, TypeError, KeyError):
                output = {'error': 'invalid_or_unavailable_iperf_report'}
        return self._record('iperf', output, vm['role'] if vm else 'ue',
                            source=json.dumps(query.model_dump(), sort_keys=True, separators=(',', ':')),
                            result=normalized)
