import asyncio
import json
import threading
import time
from pathlib import Path
from uuid import uuid4

import pytest
from pydantic import ValidationError

from shared.models.diagnosis import DiagnosisRequest, DeploymentVM
from shared.models.network_spec import ContractModel
from shared.models.plugin import PluginMetadata
from worker.deployment import agent_tools
from worker.diagnosis.plugins import create_registry, InMemoryPluginRepository, RegistryError
from worker.plugins import PluginRegistry, PluginTool
from worker.planner.plugins import PluginRegistry as PlannerRegistry


@pytest.fixture
def deployment_request():
    return DiagnosisRequest(deployment_id=uuid4(), job_id=uuid4(), spec_id=uuid4(), spec_version=1,
                            spec=json.loads(Path('shared/examples/scenarios/s1.json').read_text()),
                            failure=dict(status='not_working', vms=[dict(role='all', vmid=130, ip='10.0.0.5')]))


def metadata(plugin_id, **overrides):
    return PluginMetadata(**dict(dict(plugin_id=plugin_id, name=plugin_id, description='diagnostic tool',
                                     version='1.0.0', enabled=True), **overrides))


def repository(*records):
    return InMemoryPluginRepository(records or [metadata('checks'), metadata('logs')])


@pytest.fixture(autouse=True)
def no_ssh(monkeypatch):
    def fail(*args, **kwargs):
        pytest.fail('unexpected SSH')
    monkeypatch.setattr(agent_tools, '_ssh', fail)


def test_discovery_does_not_execute_and_default_policy_is_observation_only(deployment_request):
    registry = create_registry(repository(), deployment_request)
    asyncio.run(registry.load())
    tools = registry.list_tools()
    assert [t['name'] for t in tools] == ['logs__read_logs']
    assert tools[0]['read_only'] and tools[0]['effect'] == 'observation'
    assert tools[0]['input_schema']['additionalProperties'] is False
    assert registry.remaining_calls == 12 and len(registry.evidence) == 1
    with pytest.raises(RegistryError):
        asyncio.run(registry.execute('checks__get_checks', {}))


def test_explicit_probe_policy_exposes_checks_with_correct_effect(deployment_request, monkeypatch):
    hosts = []
    def ssh(host, command):
        hosts.append((host, command))
        return 1, json.dumps(dict(ok=False, checks=[dict(name='pdu_session', passed=False)], error_lines=[]))
    monkeypatch.setattr(agent_tools, '_ssh', ssh)
    registry = create_registry(repository(), deployment_request, allow_active_probes=True)
    asyncio.run(registry.load())
    check = registry.list_tools()[0]
    assert check['name'] == 'checks__get_checks'
    assert check['effect'] == 'active_probe' and check['read_only'] is False
    result = asyncio.run(registry.execute('checks__get_checks', {}))
    assert hosts == [('10.0.0.5', 'sudo snd-check --timeout 5')]
    assert result['evidence'][0]['result']['status'] == 'fail'
    assert result['remaining_calls'] == 11


def test_logs_use_real_adapter_and_request_snapshot(deployment_request, monkeypatch):
    seen = []
    def ssh(host, command):
        seen.append((host, command))
        return 0, json.dumps([dict(source='amf', time='now', line='token=secret registration failed')])
    monkeypatch.setattr(agent_tools, '_ssh', ssh)
    registry = create_registry(repository(), deployment_request)
    deployment_request.failure.vms[0].ip = '1.2.3.4'
    asyncio.run(registry.load())
    result = asyncio.run(registry.execute('logs__read_logs', {'source': 'amf', 'limit': 1}))
    assert seen == [('10.0.0.5', 'sudo snd-logs amf --since deploy --limit 1')]
    assert 'secret' not in json.dumps(result)
    assert result['evidence'][0]['vm_role'] == 'all'
    result['evidence'][0]['output'].clear()
    assert registry.evidence[-1].output


@pytest.mark.parametrize('name,args', [
    ('checks__get_checks', {'host': '1.2.3.4'}),
    ('logs__read_logs', {'source': 'amf', 'host': '1.2.3.4'}),
    ('logs__read_logs', {'source': 'amf', 'limit': True}),
    ('logs__read_logs', {'source': 'amf', 'limit': '50'}),
])
def test_invalid_arguments_do_not_reach_transport(deployment_request, name, args):
    registry = create_registry(repository(), deployment_request, allow_active_probes=True)
    asyncio.run(registry.load())
    with pytest.raises(ValidationError):
        asyncio.run(registry.execute(name, args))
    assert registry.remaining_calls == 12


@pytest.mark.parametrize('source', ['sshd', 'ue:unknown', 'amf; reboot'])
def test_foreign_log_sources_are_rejected(deployment_request, source):
    registry = create_registry(repository(), deployment_request)
    asyncio.run(registry.load())
    with pytest.raises(RegistryError):
        asyncio.run(registry.execute('logs__read_logs', {'source': source}))
    assert registry.remaining_calls == 12


@pytest.mark.parametrize('name', ['missing', 'ping__run', 'iperf__run', 'checks__restart'])
def test_uninstalled_or_mutation_tools_are_unavailable(deployment_request, name):
    registry = create_registry(repository(), deployment_request, allow_active_probes=True)
    asyncio.run(registry.load())
    with pytest.raises(RegistryError):
        asyncio.run(registry.execute(name, {}))


@pytest.mark.parametrize('plugin_id', ['ping', 'iperf', 'unknown'])
def test_enabled_uninstalled_plugin_fails_closed(deployment_request, plugin_id):
    registry = create_registry(repository(metadata(plugin_id)), deployment_request)
    with pytest.raises(RegistryError):
        asyncio.run(registry.load())
    with pytest.raises(RegistryError): registry.list_tools()


def test_disabled_plugins_do_not_initialize_and_enable_requires_reload(deployment_request):
    async def scenario():
        repo = repository(metadata('logs', enabled=False), metadata('iperf', enabled=False))
        registry = create_registry(repo, deployment_request)
        await registry.load()
        assert registry.list_tools() == []
        await repo.set_enabled('logs', True)
        assert registry.list_tools() == []
        await registry.load()
        assert [t['name'] for t in registry.list_tools()] == ['logs__read_logs']
        await repo.set_enabled('logs', False)
        await registry.load()
        assert registry.list_tools() == []
    asyncio.run(scenario())


@pytest.mark.parametrize('record', [metadata('checks', version='2.0.0'),
                                    metadata('logs', config={'host': 'secret-host'})])
def test_version_and_target_config_cannot_override_local_handlers(deployment_request, record):
    registry = create_registry(repository(record), deployment_request, allow_active_probes=True)
    with pytest.raises(RegistryError) as error:
        asyncio.run(registry.load())
    assert 'secret-host' not in str(error.value)
    with pytest.raises(RegistryError): registry.list_tools()


def test_budget_is_shared_and_concurrent_execution_is_serialized(deployment_request, monkeypatch):
    active = maximum = 0
    def read(*args, **kwargs):
        nonlocal active, maximum
        active += 1
        maximum = max(maximum, active)
        time.sleep(.005)
        active -= 1
        return []
    monkeypatch.setattr(agent_tools, 'read_logs', read)
    async def scenario():
        registry = create_registry(repository(), deployment_request)
        await registry.load()
        outputs = await asyncio.gather(*[registry.execute('logs__read_logs', {'source': 'amf'}) for _ in range(12)])
        assert len({o['evidence'][0]['id'] for o in outputs}) == 12
        assert registry.remaining_calls == 0
        with pytest.raises(RegistryError):
            await registry.execute('logs__read_logs', {'source': 'amf'})
    asyncio.run(scenario())
    assert maximum == 1


def test_sessions_do_not_share_targets_or_budget(deployment_request, monkeypatch):
    monkeypatch.setattr(agent_tools, 'read_logs', lambda *a, **k: [])
    async def scenario():
        first = create_registry(repository(), deployment_request)
        second = create_registry(repository(), deployment_request)
        await first.load()
        await second.load()
        await first.execute('logs__read_logs', {'source': 'amf'})
        assert first.remaining_calls == 11 and second.remaining_calls == 12
        assert len(first.evidence) == 2 and len(second.evidence) == 1
    asyncio.run(scenario())


def test_cancellation_retires_session_while_transport_finishes(deployment_request, monkeypatch):
    started, release = threading.Event(), threading.Event()
    def read(*args, **kwargs):
        started.set()
        release.wait(2)
        return []
    monkeypatch.setattr(agent_tools, 'read_logs', read)
    async def scenario():
        registry = create_registry(repository(), deployment_request)
        await registry.load()
        task = asyncio.create_task(registry.execute('logs__read_logs', {'source': 'amf'}))
        try:
            assert await asyncio.to_thread(started.wait, 1)
            task.cancel()
            with pytest.raises(asyncio.CancelledError): await task
            with pytest.raises(RegistryError): await registry.execute('logs__read_logs', {'source': 'amf'})
            with pytest.raises(RegistryError): await registry.load()
            with pytest.raises(RegistryError): registry.list_tools()
        finally:
            release.set()
    asyncio.run(scenario())


class NoArgs(ContractModel):
    pass


class ExampleProbe:
    plugin_id = 'example'
    version = '1.0.0'
    def get_tools(self):
        return [PluginTool('probe', 'Bounded test', NoArgs, lambda _: {}, False, 'active_probe'),
                PluginTool('restart', 'Mutation', NoArgs, lambda _: pytest.fail('mutation executed'), False, 'mutation')]


def test_shared_probe_policy_prepares_future_tools_but_planner_stays_read_only():
    repo = repository(metadata('example'))
    factories = {'example': lambda _: ExampleProbe()}
    planner = PlannerRegistry(repo, factories)
    asyncio.run(planner.load())
    assert planner.list_tools() == []
    shared = PluginRegistry(repo, factories, allowed_effects=frozenset({'observation', 'active_probe'}))
    asyncio.run(shared.load())
    assert [t['name'] for t in shared.list_tools()] == ['example__probe']
    assert asyncio.run(shared.execute('example__probe', {})) == {}
    with pytest.raises(RegistryError): asyncio.run(shared.execute('example__restart', {}))
    with pytest.raises(ValueError): PluginRegistry(repo, factories, allowed_effects=frozenset({'mutation'}))


def test_probe_cannot_claim_to_be_read_only():
    class Bad(ExampleProbe):
        def get_tools(self): return [PluginTool('probe', 'Bad classification', NoArgs, lambda _: {}, True, 'active_probe')]
    registry = PluginRegistry(repository(metadata('example')), {'example': lambda _: Bad()},
                              allowed_effects=frozenset({'active_probe'}))
    with pytest.raises(RegistryError): asyncio.run(registry.load())


@pytest.mark.parametrize('value', [1, 'true', None])
def test_probe_policy_is_explicit_bool(deployment_request, value):
    with pytest.raises(ValueError): create_registry(repository(), deployment_request, allow_active_probes=value)


def test_three_vm_checks_keep_deployment_roles(deployment_request, monkeypatch):
    deployment_request.failure.vms = [DeploymentVM(role=role, vmid=130+i, ip=f'10.0.0.{5+i}')
                                      for i, role in enumerate(('core', 'gnb', 'ue'))]
    seen = []
    def ssh(host, command):
        seen.append((host, command))
        return 0, json.dumps(dict(ok=True, checks=[dict(name='service', passed=True)], error_lines=[]))
    monkeypatch.setattr(agent_tools, '_ssh', ssh)
    registry = create_registry(repository(), deployment_request, allow_active_probes=True)
    asyncio.run(registry.load())
    result = asyncio.run(registry.execute('checks__get_checks', {}))
    assert [e['vm_role'] for e in result['evidence']] == ['core', 'gnb', 'ue']
    assert seen == [(f'10.0.0.{5+i}', f'sudo snd-check --timeout 5 --roles {r}')
                    for i, r in enumerate(('core', 'gnb', 'ue'))]
    assert registry.remaining_calls == 9


def test_missing_address_returns_unavailable_without_ssh(deployment_request):
    deployment_request.failure.vms[0].ip = None
    registry = create_registry(repository(), deployment_request, allow_active_probes=True)
    asyncio.run(registry.load())
    result = asyncio.run(registry.execute('checks__get_checks', {}))
    assert result['evidence'][0]['result']['status'] == 'unavailable'
    assert result['remaining_calls'] == 11


def test_separate_requests_cannot_redirect_each_others_ssh(deployment_request, monkeypatch):
    other = deployment_request.model_copy(deep=True)
    other.failure.vms[0].ip = '10.0.0.9'
    hosts = []
    monkeypatch.setattr(agent_tools, '_ssh', lambda host, cmd: (hosts.append(host) or 0, '[]'))
    async def scenario():
        a = create_registry(repository(), deployment_request)
        b = create_registry(repository(), other)
        await a.load()
        await b.load()
        await asyncio.gather(a.execute('logs__read_logs', {'source': 'amf'}),
                             b.execute('logs__read_logs', {'source': 'amf'}))
        assert a.remaining_calls == b.remaining_calls == 11
    asyncio.run(scenario())
    assert sorted(hosts) == ['10.0.0.5', '10.0.0.9']


def test_checks_keep_existing_ping_metrics_without_extra_ping_tool(deployment_request, monkeypatch):
    metrics = [dict(name='loss', value=33.3333, unit='percent'),
               dict(name='rtt_avg', value=2.2, unit='ms')]
    calls = []
    def ssh(host, command):
        calls.append(command)
        return 0, json.dumps(dict(ok=True, checks=[dict(name='ue_peer_ping', target='ue1->ue2/internet',
            passed=True, detail='2/3 replies; loss 33.3333%; RTT avg 2.2 ms', measurements=metrics)], error_lines=[]))
    monkeypatch.setattr(agent_tools, '_ssh', ssh)
    registry = create_registry(repository(), deployment_request, allow_active_probes=True)
    asyncio.run(registry.load())
    assert {t['name'] for t in registry.list_tools()} == {'checks__get_checks', 'logs__read_logs'}
    result = asyncio.run(registry.execute('checks__get_checks', {}))
    assert calls == ['sudo snd-check --timeout 5']
    evidence = result['evidence'][0]
    assert evidence['output']['checks'][0]['measurements'] == metrics
    assert evidence['result']['status'] == 'pass'
