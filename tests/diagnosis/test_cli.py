import asyncio
import json
from pathlib import Path
from uuid import uuid4

import httpx

from shared.models.diagnosis import DiagnosisRequest
from worker.diagnosis import __main__ as cli
from worker.deployment import agent_tools
from worker.planner.client import SkynetClient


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


def test_default_cli_path_uses_skynet_client_and_real_tool_adapters(monkeypatch):
    monkeypatch.setenv('SKYNET_API_KEY', 'unit-test-key')
    monkeypatch.setenv('DIAGNOSIS_MODEL', 'diagnosis-test-model')
    def ssh(host, cmd):
        if '--ping-json' in cmd:
            return 0, json.dumps(dict(schema_version='1.0', groups=[dict(dnn='internet',
                coverage=dict(strategy='ring', requested=0, executed=0))], probes=[]))
        name = 'pdu_session'
        return 0, json.dumps(dict(ok=True, checks=[dict(name=name, target='internet', passed=True), dict(name='ue_peer_coverage', target='internet', passed=True)], error_lines=[]))
    monkeypatch.setattr(agent_tools, '_ssh', ssh)
    def handler(request):
        payload = json.loads(request.content)
        assert payload['model'] == 'diagnosis-test-model'
        assert 'ue_peer_coverage' in payload['messages'][1]['content']
        assert 'observed_health' in payload['messages'][1]['content']
        return httpx.Response(200, json=dict(choices=[dict(finish_reason='stop', message=dict(
            role='assistant', content=json.dumps(dict(outcome='healthy', summary='Checks passed'))))]))
    monkeypatch.setattr(cli, 'SkynetClient', lambda settings: SkynetClient(settings, transport=httpx.MockTransport(handler)))
    assert asyncio.run(cli.execute(live_request()))['health'] == 'healthy'


def test_invalid_operator_input_is_safe(tmp_path, capsys):
    path = tmp_path / 'request.json'
    path.write_text('{"secret":"do not print"}')
    assert cli.main(['--request', str(path)]) == 2
    captured = capsys.readouterr()
    assert 'do not print' not in captured.err + captured.out


def test_default_probe_selection_does_not_send_peer_traffic(monkeypatch):
    request = live_request()
    commands = []
    def ssh(host, cmd):
        commands.append(cmd)
        return 0, json.dumps(dict(ok=True, checks=[dict(name='pdu_session', passed=True), dict(name='ue_peer_coverage', target='internet', passed=True)], error_lines=[]))
    monkeypatch.setattr(agent_tools, '_ssh', ssh)
    result = asyncio.run(cli.execute(request, checks_only=True))
    assert commands == ['sudo snd-check --timeout 5']
    assert result['health'] == 'healthy'
    assert all(e['tool'] != 'ue_connectivity' for e in result['evidence'])


def test_cli_prints_text_and_saves_private_json(tmp_path, monkeypatch, capsys):
    request = tmp_path / 'request.json'
    request.write_text(live_request().model_dump_json())
    output = tmp_path / 'result.json'
    async def execute(*args, **kwargs):
        return dict(health='unknown', summary='Not enough observations.', evidence=[])
    monkeypatch.setattr(cli, 'execute', execute)
    assert cli.main(['--request', str(request), '--output', str(output)]) == 0
    text = capsys.readouterr().out
    assert 'Not enough observations.' in text
    assert 'The available observations cannot confirm the network state.' in text
    assert not text.startswith('{')
    assert json.loads(output.read_text())['health'] == 'unknown'
    assert output.stat().st_mode & 0o777 == 0o600
    assert cli.main(['--request', str(request), '--output', str(output)]) == 2


def test_default_output_keeps_separate_complete_results(tmp_path, monkeypatch, capsys):
    request = tmp_path / 'request.json'
    request.write_text(live_request().model_dump_json())
    monkeypatch.chdir(tmp_path)
    result = dict(health='unknown', summary='Not enough observations.', evidence=[])

    async def execute(*args, **kwargs):
        return result

    monkeypatch.setattr(cli, 'execute', execute)
    for _ in range(2):
        assert cli.main(['--request', str(request)]) == 0
    outputs = list((tmp_path / '.diagnosis-lab').glob('diagnosis-*.json'))
    assert len(outputs) == 2
    assert all(json.loads(path.read_text()) == result for path in outputs)
    assert capsys.readouterr().out.count('Full JSON result:') == 2


def test_cli_rag_flags_override_environment(tmp_path, monkeypatch):
    request = tmp_path / 'request.json'
    request.write_text(live_request().model_dump_json())
    monkeypatch.setenv('DIAGNOSIS_RAG_ENABLED', 'true')
    calls = []
    async def execute(*args, **kwargs):
        calls.append(kwargs['allow_rag'])
        return dict(health='unknown', evidence=[])
    monkeypatch.setattr(cli, 'execute', execute)
    for index, flags in enumerate([[], ['--no-rag'], ['--withrag']]):
        assert cli.main(['--request', str(request), '--output', str(tmp_path / f'{index}.json'), *flags]) == 0
    assert calls == [True, False, True]
