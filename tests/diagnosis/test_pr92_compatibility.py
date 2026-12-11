"""Keep the PR92 user-visible behavior through dynamic plugin integration."""
import asyncio
import json

import pytest
from worker.diagnosis.agent import DiagnosisAgent
from worker.diagnosis.evidence import CORE_SOURCES
from worker.diagnosis.session import DiagnosisSession
from worker.planner.client import AssistantMessage, PlannerError
from tests.diagnosis.test_registry_agent_integration import (
    request_data, transport, investigation, Client, call,
)


@pytest.mark.parametrize('purpose', ['investigate', 'health_check'])
@pytest.mark.parametrize('active', [False, True])
def test_healthy_initial_checks_return_without_model_or_optional_load(request_data, transport, purpose, active):
    request_data.purpose = purpose
    if purpose == 'health_check':
        request_data.failure.status = 'ok'
    class MustNotCall:
        async def complete(self, *args):
            pytest.fail('healthy initial checks must not contact the model')
    result = asyncio.run(DiagnosisAgent(MustNotCall(), allow_active_probes=active).run(request_data))
    assert result.health == result.outcome == 'healthy'
    assert result.summary == 'The executed checks passed; unmeasured performance is outside this observation.'
    assert [item.tool for item in result.evidence] == ['deployment_result', 'get_checks']
    assert len(transport) == 1 and '--iperf-json' not in transport[0][1]


def test_discovered_log_sources_follow_actual_deployed_group(request_data, transport):
    request_data.spec.ue_groups[0].id = 'actual-phones'
    async def scenario():
        session = DiagnosisSession(request_data)
        await session.start()
        descriptor = session.descriptors['logs__read_logs']
        sources = descriptor['description'].split('Valid sources: ', 1)[1].split(', ')
        assert set(sources) == CORE_SOURCES | {'gnb', 'ue:actual-phones'}
        assert 'ue:ues' not in sources
        await session.execute('logs__read_logs', {'source': 'ue:actual-phones'})
    asyncio.run(scenario())
    assert len(transport) == 2 and 'ue:actual-phones' in transport[-1][1]


@pytest.mark.parametrize('failure, expected', [
    ('provider', 'The model service is unavailable to complete diagnosis.'),
    ('invalid_result', 'The model did not produce a valid diagnosis within the correction limit.'),
    ('invalid_id', 'The model returned invalid tool call identifiers.'),
])
def test_fixed_failure_summaries_remain_english(request_data, transport, investigation, failure, expected):
    class Unavailable:
        async def complete(self, *args):
            raise PlannerError('private provider error')
    client = (Unavailable() if failure == 'provider' else
              Client(AssistantMessage(role='assistant', content='invalid')) if failure == 'invalid_result' else
              Client(call('checks__get_checks', id='../../invalid')))
    result = asyncio.run(DiagnosisAgent(client, max_corrections=0).run(request_data))
    assert result.summary == expected and result.outcome == 'inconclusive'
    assert result.health == 'unknown'
    assert 'private provider error' not in result.model_dump_json()
