import json
from tests.diagnosis.test_evidence import diagnosis_request, no_real_ssh
from pydantic import ValidationError
import pytest
from worker.diagnosis.evidence import EvidenceCollector, LogQuery, MAX_OUTPUT_BYTES
from worker.deployment import agent_tools

def test_previous_invocations_and_log_observation(diagnosis_request, monkeypatch):
    seen = []
    def read(*args, **kwargs):
        seen.append(kwargs['since'])
        return [dict(source='amf', time='now', line='crash')]
    monkeypatch.setattr(agent_tools, 'read_logs', read)
    item = EvidenceCollector(diagnosis_request).logs(LogQuery(source='amf', since='30'))
    assert seen == ['30']
    assert item.result.status == 'not_run'
    with pytest.raises(ValidationError):
        LogQuery(source='amf', since='yesterday')


def test_large_logs_keep_complete_entries_and_omissions(diagnosis_request, monkeypatch):
    lines = [dict(source='amf', time='now', line=f'{i:04d} ' + 'é' * 170) for i in range(100)]
    monkeypatch.setattr(agent_tools, 'read_logs', lambda *a, **k: lines)
    item = EvidenceCollector(diagnosis_request).logs(LogQuery(source='amf', limit=100))
    assert len(json.dumps(item.output, ensure_ascii=False).encode()) <= MAX_OUTPUT_BYTES
    assert item.output['truncated']
    assert item.output['omitted_lines'] + len(item.output['lines']) == 100
    assert item.output['lines'] and all(line in lines for line in item.output['lines'])
    assert item.result.status == 'not_run'


def test_truncated_logs_prefer_newest_and_keep_chronological_order():
    from worker.diagnosis.evidence import _compact_logs
    lines = [dict(source='amf', time=f'{i:04d}', line=f'{i:04d} ' + 'é' * 150) for i in range(100)]
    output = _compact_logs(lines)
    kept = output['lines']
    assert output['truncated'] and 0 < len(kept) < len(lines)
    assert kept == lines[-len(kept):]
    assert output['omitted_lines'] == len(lines) - len(kept)
    assert len(json.dumps(output, ensure_ascii=False).encode()) <= MAX_OUTPUT_BYTES


def test_oversized_newest_entry_is_omitted_whole_with_exact_counts():
    from worker.diagnosis.evidence import _compact_logs
    lines = [dict(source='amf', time='earlier', line='complete earlier line'),
             dict(source='amf', time='latest', line='x' * MAX_OUTPUT_BYTES)]
    output = _compact_logs(lines)
    assert output['lines'] == lines[:1]
    assert output['total_lines'] == 2 and output['omitted_lines'] == 1
    assert len(json.dumps(output, ensure_ascii=False).encode()) <= MAX_OUTPUT_BYTES
