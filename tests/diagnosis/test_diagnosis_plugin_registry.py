import asyncio
import json
from pathlib import Path
from uuid import uuid4

import pytest

from shared.models.diagnosis import DiagnosisRequest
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
