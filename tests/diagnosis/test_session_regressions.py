"""PR96 regressions: execution boundaries, deterministic health and model outcomes."""
import asyncio
import json
import threading

import pytest
from pydantic import ValidationError
from shared.models.diagnosis import DiagnosisResult
from shared.models.plugin import PluginMetadata
from worker.plugins import PluginTool, PluginRegistry, InMemoryPluginRepository, RegistryError
from worker.diagnosis.agent import DiagnosisAgent
from worker.diagnosis.session import DiagnosisSession
from worker.diagnosis.iperf import IperfQuery
from worker.deployment import agent_tools
from worker.planner.client import AssistantMessage, PlannerError
from tests.diagnosis.test_registry_agent_integration import (
    request_data, transport, investigation, refresh, PAIR, Client, call, final, iperf_report, repo,
)


@pytest.mark.parametrize('arguments', [PAIR | {'duration': 0}, PAIR | {'destination_imsi': '001010000009999'},
    PAIR | {'dnn': 'foreign'}, PAIR | {'source_imsi': PAIR['destination_imsi']}, PAIR | {'host': '8.8.8.8'}])
def test_rejected_active_call_never_hides_measured_health(request_data, transport, arguments):
    async def scenario():
        session = DiagnosisSession(request_data, allow_active_probes=True)
        await session.start()
        assert session.health == 'healthy'
        before = session.evidence
        with pytest.raises((RegistryError, ValidationError)):
            await session.execute('iperf__run', arguments)
        assert session.health == 'healthy' and not session.pending_probes
        assert session.evidence == before and len(transport) == 1
    asyncio.run(scenario())


@pytest.mark.parametrize('repository, authorized', [(None, False), (repo('checks', 'logs'), True)])
def test_policy_rejection_cannot_bypass_registry_or_change_health(request_data, transport, repository, authorized):
    async def scenario():
        session = DiagnosisSession(request_data, repository, allow_active_probes=authorized)
        await session.start()
        with pytest.raises(RegistryError):
            await session.execute('iperf__run', PAIR)
        assert session.health == 'healthy' and not session.pending_probes
        assert len(transport) == 1
    asyncio.run(scenario())


def test_invalid_model_call_preserves_health_and_returns_safe_feedback(request_data, transport, investigation):
    client = Client(refresh(), call('iperf__run', PAIR | {'source_imsi': '001010000009999'}), final('healthy'))
    result = asyncio.run(DiagnosisAgent(client, allow_active_probes=True).run(request_data))
    assert result.health == 'healthy' and result.outcome == 'healthy'
    assert len(result.evidence) == 3 and len(transport) == 2
    assert json.loads(client.sent[2][0][-1]['content'])['error'] == 'tool_unavailable_or_invalid_arguments'


def test_started_handler_failure_is_pending_until_matching_retry(request_data, transport, monkeypatch):
    calls = 0
    def run(*a, **k):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError('private execution failure')
        return iperf_report(k['protocol'])
    monkeypatch.setattr(agent_tools, 'run_ue_iperf', run)
    async def scenario():
        session = DiagnosisSession(request_data, allow_active_probes=True)
        await session.start()
        with pytest.raises(RegistryError):
            await session.execute('iperf__run', PAIR)
        pending = set(session.pending_probes)
        assert pending and session.health == 'unknown'
        # UDP and reverse direction are distinct scopes, even for the same UEs.
        await session.execute('iperf__run', PAIR | {'protocol': 'udp'})
        assert session.pending_probes == pending and session.health == 'unknown'
        # Explicit defaults and omitted defaults identify the same retry.
        await session.execute('iperf__run', IperfQuery(**PAIR).model_dump())
        assert not session.pending_probes and session.health == 'healthy'
    asyncio.run(scenario())


def test_success_on_different_targets_does_not_clear_started_failure(request_data, transport, monkeypatch):
    request_data.spec.ue_groups[0].count = 3
    def run(*a, **k):
        if k['destination_imsi'] == PAIR['destination_imsi']:
            raise RuntimeError('interrupted')
        return iperf_report() | {'destination_imsi': k['destination_imsi']}
    monkeypatch.setattr(agent_tools, 'run_ue_iperf', run)
    async def scenario():
        session = DiagnosisSession(request_data, allow_active_probes=True)
        await session.start()
        with pytest.raises(RegistryError):
            await session.execute('iperf__run', PAIR)
        pending = set(session.pending_probes)
        await session.execute('iperf__run', PAIR | {'destination_imsi': '001010000000003'})
        assert pending == session.pending_probes and session.health == 'unknown'
        # A refused retry also cannot clear the earlier attempt.
        with pytest.raises(ValidationError):
            await session.execute('iperf__run', PAIR | {'duration': 0})
        assert pending == session.pending_probes
    asyncio.run(scenario())


def test_cancellation_retires_registry_and_preserves_pending_snapshot(request_data, transport, monkeypatch):
    entered, release = threading.Event(), threading.Event()
    def run(*a, **k):
        entered.set()
        release.wait(5)
        return iperf_report()
    monkeypatch.setattr(agent_tools, 'run_ue_iperf', run)
    async def scenario():
        session = DiagnosisSession(request_data, allow_active_probes=True)
        await session.start()
        task = asyncio.create_task(session.execute('iperf__run', PAIR))
        try:
            assert await asyncio.to_thread(entered.wait, 2)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            snapshot = session.evidence
            assert session.pending_probes and session.health == 'unknown'
            with pytest.raises(RegistryError):
                await session.execute('iperf__run', PAIR)
            release.set()
            return snapshot
        finally:
            release.set()
    snapshot = asyncio.run(scenario())
    assert [e.tool for e in snapshot] == ['deployment_result', 'get_checks']


@pytest.mark.parametrize('health', ['healthy', 'unhealthy', 'unknown'])
def test_provider_outage_preserves_each_observed_health(request_data, transport, monkeypatch, health):
    if health != 'healthy':
        report = (dict(ok=False, checks=[dict(name='pdu_session', passed=False)], error_lines=[])
                  if health == 'unhealthy' else dict(ok=True, checks=[dict(name='pdu_session', passed=True)], error_lines=[]))
        monkeypatch.setattr(agent_tools, 'get_checks', lambda _: report)
    class Unavailable:
        async def complete(self, *a):
            raise PlannerError('private details')
    result = asyncio.run(DiagnosisAgent(Unavailable()).run(request_data))
    assert result.health == health and result.outcome == ('healthy' if health == 'healthy' else 'inconclusive')
    assert 'private details' not in result.model_dump_json()


@pytest.mark.parametrize('limit', ['invalid', 'round', 'calls', 'context', 'timeout'])
def test_inconclusive_exits_preserve_healthy_checks(request_data, transport, monkeypatch, limit, investigation):
    kwargs = {}
    if limit == 'invalid':
        client = Client(refresh(), AssistantMessage(role='assistant', content='invalid'))
        kwargs['max_corrections'] = 0
    elif limit == 'round':
        client = Client(refresh(), call('unknown'))
        # Refresh before the final-answer-only round; it cannot execute in that round.
        kwargs['max_rounds'] = 2
    elif limit == 'calls':
        client = Client(refresh(), call('unknown'), final())
        kwargs['max_tool_calls'] = 2
    elif limit == 'context':
        monkeypatch.setattr('worker.diagnosis.agent.MAX_CONTEXT_BYTES', 1)
        client = Client()
    else:
        class Slow:
            first = True
            async def complete(self, *a):
                if self.first:
                    self.first = False
                    return refresh()
                await asyncio.sleep(10)
        client = Slow()
        kwargs['timeout_seconds'] = .1
    result = asyncio.run(DiagnosisAgent(client, **kwargs).run(request_data))
    assert result.health == ('unknown' if limit == 'context' else 'healthy') and result.outcome == 'inconclusive'


@pytest.mark.parametrize('protocol', ['tcp', 'udp'])
def test_model_measurement_explanation_survives_and_is_scrubbed(request_data, transport, protocol, investigation):
    text = 'Received 800000 bps; bounded sample, no QoS acceptance criteria. password="private"'
    client = Client(refresh(), call('iperf__run', PAIR | {'protocol': protocol}),
                    AssistantMessage(role='assistant', content=json.dumps(dict(outcome='healthy', summary=text))))
    result = asyncio.run(DiagnosisAgent(client, allow_active_probes=True).run(request_data))
    assert result.health == 'healthy' and '800000 bps' in result.summary and 'private' not in result.summary
    assert result.evidence[-1].result.measurements


def test_healthy_result_contract_keeps_cause_and_reference_guards(request_data, transport):
    result = asyncio.run(DiagnosisAgent(Client(final())).run(request_data))
    assert result.health == 'healthy' and result.outcome == 'healthy'
    for changes in [dict(outcome='diagnosed', cause='invented', cause_evidence_ids=['e2']),
                    dict(cause='invented'), dict(cause_evidence_ids=['unknown']), dict(health='unknown', outcome='healthy')]:
        with pytest.raises(ValidationError):
            DiagnosisResult.model_validate(result.model_dump() | changes)


def test_execution_boundary_is_generic_for_active_plugins():
    """The hook belongs to the shared registry, not a ping/iperf name check."""
    events = []
    class Plugin:
        plugin_id, version = 'custom', '1.0.0'
        def get_tools(self):
            return [PluginTool('run', 'custom probe', IperfQuery, self.run, False, 'active_probe', self.preflight)]
        def preflight(self, query):
            if query.protocol == 'udp':
                raise ValueError('authorization refused')
        def run(self, query):
            events.append('handler')
            raise RuntimeError('execution interrupted')
    async def scenario():
        reg = PluginRegistry(InMemoryPluginRepository([PluginMetadata(plugin_id='custom', name='custom',
            description='custom', version='1.0.0', enabled=True)]), {'custom': lambda _: Plugin()},
            allowed_effects=frozenset({'active_probe'}))
        await reg.load()
        for arguments in [PAIR | {'duration': 0}, PAIR | {'protocol': 'udp'}]:
            with pytest.raises((ValidationError, RegistryError)):
                await reg.execute('custom__run', arguments, on_started=lambda _: events.append('started'))
        assert events == []
        with pytest.raises(RegistryError):
            await reg.execute('custom__run', PAIR, on_started=lambda _: events.append('started'))
        assert events == ['started', 'handler']
    asyncio.run(scenario())


def test_unavailable_evidence_retry_resolves_only_matching_scope(request_data, transport, monkeypatch):
    attempts = 0
    def run(*a, **k):
        nonlocal attempts
        attempts += 1
        return {'error': 'tool missing'} if attempts == 1 else iperf_report(k['protocol'])
    monkeypatch.setattr(agent_tools, 'run_ue_iperf', run)
    async def scenario():
        session = DiagnosisSession(request_data, allow_active_probes=True)
        await session.start()
        await session.execute('iperf__run', PAIR)
        pending = set(session.pending_probes)
        assert pending and session.health == 'unknown'
        await session.execute('iperf__run', PAIR | {'protocol': 'udp'})
        assert session.health == 'unknown' and pending == session.pending_probes
        await session.execute('iperf__run', PAIR)
        assert session.health == 'healthy' and not session.pending_probes
    asyncio.run(scenario())


def test_distinct_sessions_keep_probe_state_budget_and_targets_isolated(request_data, transport, monkeypatch):
    def run(vms, **k):
        if vms[0]['ip'] == '10.0.0.5':
            raise RuntimeError('interrupted')
        return iperf_report()
    monkeypatch.setattr(agent_tools, 'run_ue_iperf', run)
    second = request_data.model_copy(deep=True)
    second.failure.vms[0].ip = '10.0.0.6'
    async def scenario():
        a, b = [DiagnosisSession(r, allow_active_probes=True) for r in (request_data, second)]
        await asyncio.gather(a.start(), b.start())
        with pytest.raises(RegistryError):
            await a.execute('iperf__run', PAIR)
        await b.execute('iperf__run', PAIR)
        assert a.health == 'unknown' and a.pending_probes
        assert b.health == 'healthy' and not b.pending_probes
        assert len(a.evidence) == 2 and len(b.evidence) == 3
        assert a.registry is not b.registry
        snapshot = b.evidence
        snapshot.clear()
        assert len(b.evidence) == 3
    asyncio.run(scenario())
