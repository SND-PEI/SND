import asyncio
import json
from pathlib import Path
from uuid import uuid4

from shared.models.diagnosis import DiagnosisRequest
from worker.diagnosis import __main__ as cli
from worker.deployment import agent_tools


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
