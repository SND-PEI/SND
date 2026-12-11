import json
import subprocess
from pathlib import Path
from uuid import uuid4

import pytest
from pydantic import ValidationError

from shared.models.diagnosis import DiagnosisRequest
from worker.diagnosis.evidence import EvidenceCollector, LogQuery, MAX_CALLS, MAX_OUTPUT_BYTES
from worker.deployment import agent_tools


@pytest.fixture
def diagnosis_request():
    return DiagnosisRequest(deployment_id=uuid4(), job_id=uuid4(), spec_id=uuid4(), spec_version=1,
                            spec=json.loads(Path('shared/examples/scenarios/s1.json').read_text()),
                            failure=dict(status='not_working', checks=[], error_lines=[],
                                         vms=[dict(role='all', vmid=130, ip='10.0.0.5')]))


@pytest.fixture(autouse=True)
def no_real_ssh(monkeypatch):
    def fail(*args, **kwargs):
        pytest.fail('unexpected SSH call')
    monkeypatch.setattr(agent_tools, '_ssh', fail)


def report(passed=True):
    return dict(ok=passed, checks=[dict(name='registration', passed=passed)], error_lines=[])


def test_checks_keep_roles_and_continue_after_failure(diagnosis_request, monkeypatch):
    diagnosis_request.failure.vms = [dict(role=r, vmid=130+i, ip=f'10.0.0.{5+i}') for i, r in enumerate(('core', 'gnb', 'ue'))]
    diagnosis_request = DiagnosisRequest.model_validate_json(diagnosis_request.model_dump_json(warnings=False))
    calls = []
    def ssh(host, command):
        calls.append((host, command))
        if host == '10.0.0.6':
            raise subprocess.TimeoutExpired('ssh', 30)
        return 0, json.dumps(report())
    monkeypatch.setattr(agent_tools, '_ssh', ssh)
    collector = EvidenceCollector(diagnosis_request)
    items = collector.checks()
    assert [i.vm_role for i in items] == ['core', 'gnb', 'ue']
    assert items[0].output['ok'] and items[2].output['ok']
    assert items[1].output['ok'] is False
    assert [cmd for _, cmd in calls] == [f'sudo snd-check --timeout 5 --roles {r}' for r in ('core', 'gnb', 'ue')]
    assert collector.remaining_calls == MAX_CALLS - 3


@pytest.mark.parametrize('source,role', [('amf', 'core'), ('gnb', 'gnb'), ('ue:ues-embb', 'ue')])
def test_log_routing(diagnosis_request, monkeypatch, source, role):
    # Use the scenario's actual group ID rather than a caller-invented source.
    if source.startswith('ue:'):
        source = f'ue:{diagnosis_request.spec.ue_groups[0].id}'
    diagnosis_request.failure.vms = [dict(role=r, vmid=130+i, ip=f'10.0.0.{5+i}') for i, r in enumerate(('core', 'gnb', 'ue'))]
    diagnosis_request = DiagnosisRequest.model_validate_json(diagnosis_request.model_dump_json(warnings=False))
    sent = []
    def read(vms, selected, **kw):
        sent.append((vms, selected, kw))
        return [dict(source=selected, time='now', line='failed')]
    monkeypatch.setattr(agent_tools, 'read_logs', read)
    item = EvidenceCollector(diagnosis_request).logs(LogQuery(source=source, limit=1))
    assert item.vm_role == role and item.source == source
    assert sent[0][0][0]['role'] == role
    assert sent[0][2] == dict(contains=None, since='deploy', limit=1)


def test_missing_addresses_and_empty_deployment(diagnosis_request):
    diagnosis_request.failure.vms[0].ip = None
    collector = EvidenceCollector(diagnosis_request)
    assert collector.checks()[0].output == {'error': 'vm_address_unavailable'}
    assert collector.logs(LogQuery(source='amf')).output == {'error': 'vm_address_unavailable'}
    diagnosis_request.failure.vms = []
    collector = EvidenceCollector(diagnosis_request)
    assert collector.checks() == []
    assert collector.logs(LogQuery(source='gnb')).output == {'error': 'vm_address_unavailable'}
    assert collector.evidence[0].tool == 'deployment_result'


@pytest.mark.parametrize('source', ['sshd', 'ue:unknown', 'amf; reboot', '../amf'])
def test_unknown_source_is_rejected_without_using_budget(diagnosis_request, source):
    collector = EvidenceCollector(diagnosis_request)
    with pytest.raises(ValueError):
        collector.logs(LogQuery(source=source))
    assert collector.remaining_calls == MAX_CALLS


@pytest.mark.parametrize('data', [dict(source='amf', limit=n) for n in (0, 101, True, '50')]
                         + [dict(source='amf', host='1.2.3.4'), dict(source='amf', contains='x'*201)])
def test_query_limits(data):
    with pytest.raises(ValidationError):
        LogQuery.model_validate(data)


def test_budget_includes_failures_and_evidence_ids_are_unique(diagnosis_request):
    diagnosis_request.failure.vms[0].ip = None
    collector = EvidenceCollector(diagnosis_request)
    for _ in range(MAX_CALLS):
        collector.logs(LogQuery(source='amf'))
    with pytest.raises(RuntimeError):
        collector.logs(LogQuery(source='amf'))
    with pytest.raises(RuntimeError):
        collector.checks()
    assert len(collector.evidence) == MAX_CALLS + 1
    assert len({e.id for e in collector.evidence}) == MAX_CALLS + 1


@pytest.mark.parametrize('output', [None, [], {'ok': 'true', 'checks': [], 'error_lines': []},
                                  {'ok': True, 'checks': [{'passed': 'false'}], 'error_lines': []}])
def test_bad_checks_become_error_evidence(diagnosis_request, monkeypatch, output):
    monkeypatch.setattr(agent_tools, 'get_checks', lambda _: output)
    assert EvidenceCollector(diagnosis_request).checks()[0].output == {'error': 'invalid_tool_output'}


@pytest.mark.parametrize('output,error', [([{'source': 'gnb', 'line': 'x', 'time': 'now'}], 'invalid_tool_output'),
                                         (42, 'invalid_tool_output'),
                                         ([dict(source='amf', time='now', line='x')] * 51, 'output_limit_exceeded'),
                                         ({'error': 'x' * MAX_OUTPUT_BYTES}, 'output_limit_exceeded')])
def test_bad_or_large_logs(diagnosis_request, monkeypatch, output, error):
    monkeypatch.setattr(agent_tools, 'read_logs', lambda *a, **k: output)
    assert EvidenceCollector(diagnosis_request).logs(LogQuery(source='amf')).output == {'error': error}


def test_redaction_and_snapshot_isolation(diagnosis_request, monkeypatch):
    diagnosis_request.failure.error_lines = ['password=hunter2 token=abc Bearer abcdef']
    collector = EvidenceCollector(diagnosis_request)
    diagnosis_request.failure.vms[0].ip = '1.2.3.4'
    def read(vms, *args, **kwargs):
        assert vms[0]['ip'] == '10.0.0.5'
        return [dict(source='amf', time='now', line='password=hunter2 Bearer abcdef')]
    monkeypatch.setattr(agent_tools, 'read_logs', read)
    item = collector.logs(LogQuery(source='amf'))
    assert 'hunter2' not in item.model_dump_json() and 'abcdef' not in item.model_dump_json()
    assert 'hunter2' not in collector.evidence[0].model_dump_json()
    item.output[0]['line'] = 'mutated'
    copy = collector.evidence
    copy.clear()
    assert len(collector.evidence) == 2
    assert collector.evidence[1].output[0]['line'] != 'mutated'


@pytest.mark.parametrize('exc', [OSError('secret'), subprocess.TimeoutExpired('ssh', 30), ValueError('bad json')])
def test_tool_exceptions(diagnosis_request, monkeypatch, exc):
    def fail(*a, **kw):
        raise exc
    monkeypatch.setattr(agent_tools, 'read_logs', fail)
    assert EvidenceCollector(diagnosis_request).logs(LogQuery(source='amf')).output == {'error': 'logs_unavailable'}


def test_quoted_credentials_and_nested_secret_fields(diagnosis_request, monkeypatch):
    monkeypatch.setattr(agent_tools, 'get_checks', lambda _: dict(
        ok=False, checks=[dict(passed=False, password='two words', nested={'opc': 'abcd'},
                               detail='token="two words" password=\'other words\'')], error_lines=[]))
    item = EvidenceCollector(diagnosis_request).checks()[0]
    text = item.model_dump_json()
    assert 'two words' not in text and 'other words' not in text and 'abcd' not in text


def test_oversized_initial_failure_is_not_exposed(diagnosis_request):
    diagnosis_request.failure.error_lines = ['x' * MAX_OUTPUT_BYTES]
    item = EvidenceCollector(diagnosis_request).evidence[0]
    assert item.output == {'error': 'output_limit_exceeded'}


def test_malformed_json_from_transport(diagnosis_request, monkeypatch):
    monkeypatch.setattr(agent_tools, '_ssh', lambda *args: (0, '{not json'))
    collector = EvidenceCollector(diagnosis_request)
    assert collector.checks()[0].output['ok'] is False
    assert 'error' in collector.logs(LogQuery(source='amf')).output


def test_contradictory_check_success_is_rejected(diagnosis_request, monkeypatch):
    monkeypatch.setattr(agent_tools, 'get_checks', lambda _: dict(
        ok=True, checks=[dict(passed=False)], error_lines=[]))
    assert EvidenceCollector(diagnosis_request).checks()[0].output == {'error': 'invalid_tool_output'}


def test_normalized_unavailable_is_not_a_failed_measurement(diagnosis_request, monkeypatch):
    monkeypatch.setattr(agent_tools, 'get_checks', lambda _: {'bad': 'shape'})
    result = EvidenceCollector(diagnosis_request).checks()[0].result
    assert result.status == 'unavailable' and result.measurements == []


def test_normalized_checks_sample_coverage_is_partial(diagnosis_request, monkeypatch):
    monkeypatch.setattr(agent_tools, 'get_checks', lambda _: dict(ok=False, error_lines=[],
                        checks=[dict(name='ue_peer_coverage', target='internet', passed=False)]))
    assert EvidenceCollector(diagnosis_request).checks()[0].result.status == 'partial'


def test_normalized_actual_failure_retains_original_checks(diagnosis_request, monkeypatch):
    monkeypatch.setattr(agent_tools, 'get_checks', lambda _: report(False))
    item = EvidenceCollector(diagnosis_request).checks()[0]
    assert item.result.status == 'fail' and item.output == report(False)
    assert item.result.measurements == []


def test_normalized_non_success_report_does_not_pass(diagnosis_request, monkeypatch):
    monkeypatch.setattr(agent_tools, 'get_checks', lambda _: dict(
        ok=False, checks=[dict(name='pdu_session', passed=True)], error_lines=[]))
    assert EvidenceCollector(diagnosis_request).checks()[0].result.status == 'unavailable'


def test_large_report_prioritizes_failures_and_exact_omission_counts(diagnosis_request, monkeypatch):
    checks = [dict(name='pdu_session', target=f'ue{i}', passed=True, detail='session present') for i in range(300)]
    checks += [dict(name='ping', target='failed-ue', passed=False, detail='loss 100%')]
    raw = dict(ok=False, checks=checks, error_lines=[])
    monkeypatch.setattr(agent_tools, 'get_checks', lambda _: raw)
    item = EvidenceCollector(diagnosis_request).checks()[0]
    assert item.result.status == 'fail' and 'error' not in item.output
    assert any(c['target'] == 'failed-ue' for c in item.output['checks'])
    summary = item.output['report_summary']
    assert summary['total_checks'] == 301 and summary['failed_checks'] == 1
    assert summary['omitted_failed'] == 0 and summary['omitted_passed'] == 201
    assert len(json.dumps(item.output, ensure_ascii=False).encode()) <= MAX_OUTPUT_BYTES


def test_more_than_100_failed_checks_are_counted_without_claiming_all_details(diagnosis_request, monkeypatch):
    raw = dict(ok=False, checks=[dict(name='ping', target=f'ue{i}', passed=False, detail='loss 100%') for i in range(200)], error_lines=[])
    monkeypatch.setattr(agent_tools, 'get_checks', lambda _: raw)
    collector = EvidenceCollector(diagnosis_request)
    item = collector.checks()[0]
    summary = item.output['report_summary']
    assert summary['failed_checks'] == 200 and summary['omitted_failed'] == 100
    assert summary['by_check']['ping']['failed'] == 200
    assert item.result.status == 'fail'
    from worker.diagnosis.agent import observed_health
    assert observed_health(diagnosis_request, collector.evidence) == 'unhealthy'


def test_oversized_failure_or_error_line_cannot_become_healthy_when_omitted(diagnosis_request, monkeypatch):
    from worker.diagnosis.agent import observed_health
    for checks, errors, expected_health in [
        ([dict(name='ping', passed=False, detail='x'*MAX_OUTPUT_BYTES), dict(name='pdu_session', passed=True)], [], 'unhealthy'),
        ([dict(name='pdu_session', passed=True)], ['x'*MAX_OUTPUT_BYTES], 'unknown'),
    ]:
        monkeypatch.setattr(agent_tools, 'get_checks', lambda _: dict(ok=False, checks=checks, error_lines=errors))
        collector = EvidenceCollector(diagnosis_request)
        item = collector.checks()[0]
        assert 'error' not in item.output
        assert observed_health(diagnosis_request, collector.evidence) == expected_health
        summary = item.output['report_summary']
        assert summary['omitted_failed'] + summary['omitted_error_lines'] > 0
        assert len(json.dumps(item.output, ensure_ascii=False).encode()) <= MAX_OUTPUT_BYTES


def test_expanding_redaction_still_respects_evidence_byte_limit(diagnosis_request, monkeypatch):
    raw = dict(ok=False, checks=[dict(name='ping', passed=False, detail='token=x '*1000) for _ in range(10)], error_lines=[])
    monkeypatch.setattr(agent_tools, 'get_checks', lambda _: raw)
    item = EvidenceCollector(diagnosis_request).checks()[0]
    assert 'error' not in item.output and 'token=x' not in item.model_dump_json()
    assert len(json.dumps(item.output, ensure_ascii=False).encode()) <= MAX_OUTPUT_BYTES
