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
    lines = [dict(source='amf', time='now', line='é' * 170) for _ in range(100)]
    monkeypatch.setattr(agent_tools, 'read_logs', lambda *a, **k: lines)
    item = EvidenceCollector(diagnosis_request).logs(LogQuery(source='amf', limit=100))
    assert len(json.dumps(item.output, ensure_ascii=False).encode()) <= MAX_OUTPUT_BYTES
    assert item.output['truncated']
    assert item.output['omitted_lines'] + len(item.output['lines']) == 100
    assert item.output['lines'] and all(line in lines for line in item.output['lines'])
    assert item.result.status == 'not_run'
