import asyncio
import pytest
from tests.diagnosis.test_diagnosis_plugin_registry import deployment_request, metadata, repository, no_ssh
from worker.diagnosis.plugins import create_registry, RegistryError
from worker.planner.plugins import PluginRegistry as PlannerRegistry

def test_agents_ignore_other_owners_but_reject_unknown_owned_plugins(deployment_request):
    repo = repository(metadata('unknown-planner', agent='planner'), metadata('checks'), metadata('logs'))
    diagnosis = create_registry(repo, deployment_request)
    asyncio.run(diagnosis.load())
    assert len(diagnosis.list_tools()) == 2
    with pytest.raises(RegistryError, match='not installed'):
        asyncio.run(PlannerRegistry(repo, {}).load())
    repo = repository(metadata('unknown-diagnosis', agent='diagnosis'))
    asyncio.run(PlannerRegistry(repo, {}).load())
    with pytest.raises(RegistryError, match='not installed'):
        asyncio.run(create_registry(repo, deployment_request).load())
    assert [r.plugin_id for r in asyncio.run(repo.list_enabled('diagnosis'))] == ['unknown-diagnosis']
