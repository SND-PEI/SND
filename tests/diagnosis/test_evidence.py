import json
import subprocess
from pathlib import Path
from uuid import uuid4

import pytest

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


@pytest.mark.parametrize('source', ['sshd', 'ue:unknown', 'amf; reboot', '../amf'])
def test_unknown_source_is_rejected_without_using_budget(diagnosis_request, source):
    collector = EvidenceCollector(diagnosis_request)
    with pytest.raises(ValueError):
        collector.logs(LogQuery(source=source))
    assert collector.remaining_calls == MAX_CALLS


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


def test_contradictory_check_success_is_rejected(diagnosis_request, monkeypatch):
    monkeypatch.setattr(agent_tools, 'get_checks', lambda _: dict(
        ok=True, checks=[dict(passed=False)], error_lines=[]))
    assert EvidenceCollector(diagnosis_request).checks()[0].output == {'error': 'invalid_tool_output'}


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
