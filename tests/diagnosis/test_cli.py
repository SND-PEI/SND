"""Command line, saved report and hidden secrets."""
import asyncio
import json
from copy import deepcopy
from pathlib import Path
from uuid import uuid4

import pytest

from shared.diagnosis_safety import MAX_OUTPUT_BYTES, bounded, scrub
from shared.models.diagnosis import DiagnosisRequest
from worker.deployment import agent_tools
from worker.diagnosis import __main__ as cli
from worker.diagnosis.evidence import _scrub
from worker.diagnosis.reporting import save_report


def live_request():
    return DiagnosisRequest(purpose='health_check', deployment_id=uuid4(), job_id=uuid4(), spec_id=uuid4(),
                            spec_version=1,
                            spec=json.loads(Path('shared/examples/scenarios/s1.json').read_text()),
                            failure=dict(status='ok', vms=[dict(role='all', vmid=130, ip='10.0.0.5')]))


def test_checks_only_executes_production_tools_without_model(monkeypatch):
    calls = []
    def ssh(host, cmd):
        calls.append((host, cmd))
        if '--ping-json' in cmd:
            return 0, json.dumps(dict(schema_version='1.0', groups=[dict(dnn='internet',
                coverage=dict(strategy='ring', requested=0, executed=0))], probes=[]))
        name = 'pdu_session'
        return 0, json.dumps(dict(ok=True, checks=[dict(name=name, target='internet', passed=True), dict(name='ue_peer_coverage', target='internet', passed=True)], error_lines=[]))
    monkeypatch.setattr(agent_tools, '_ssh', ssh)
    result = asyncio.run(cli.execute(live_request(), checks_only=True))
    assert calls == [('10.0.0.5', 'sudo snd-check --timeout 5')]
    assert result['health'] == 'healthy'


def test_invalid_operator_input_is_safe(tmp_path, capsys):
    path = tmp_path / 'request.json'
    path.write_text('{"secret":"do not print"}')
    assert cli.main(['--request', str(path)]) == 2
    captured = capsys.readouterr()
    assert 'do not print' not in captured.err + captured.out


def test_report_is_private_scrubbed_and_not_overwritten(tmp_path):
    path = tmp_path / 'private' / 'report.json'
    save_report(path, dict(password='secret-value', status='blocked'))
    assert path.stat().st_mode & 0o777 == 0o600
    assert path.parent.stat().st_mode & 0o777 == 0o700
    assert 'secret-value' not in path.read_text()
    with pytest.raises(FileExistsError):
        save_report(path, dict(status='other'))
    assert json.loads(path.read_text())['status'] == 'blocked'


def test_nested_api_keys_and_tokens_are_scrubbed_without_changing_metrics():
    value={'API_KEY':'key-value','nested':[{'apiKey':'other-value','authorization':'Bearer private'}],
           'measurements':[{'name':'received_bitrate','value':900000.0,'unit':'bps'}]}
    original=deepcopy(value)
    clean=scrub(value)
    assert clean['API_KEY']==clean['nested'][0]['apiKey']=='[REDACTED]'
    assert 'private' not in str(clean) and 'other-value' not in str(clean)
    assert clean['measurements']==value['measurements'] and value==original
    assert _scrub(value)['measurements'] == clean['measurements']
    assert _scrub({'password': 'secret-value'}) == {'password': '[REDACTED]'}


def test_quoted_credentials_and_private_key_blocks_are_scrubbed():
    value='password="two words" api_key=credential Bearer bearer-value\n-----BEGIN PRIVATE KEY-----\nkey-data\n-----END PRIVATE KEY-----'
    clean=scrub(value)
    assert all(secret not in clean for secret in ('two words','credential','bearer-value','key-data'))


def test_redaction_expansion_cannot_bypass_output_limit():
    # Fits before the secrets are hidden (~15 KB), is over the limit after it (~28 KB).
    value={'api_key':'x','lines':['token=x']*1400}
    assert len(json.dumps(value)) < MAX_OUTPUT_BYTES
    assert bounded(value)=={'error':'output_limit_exceeded'}
