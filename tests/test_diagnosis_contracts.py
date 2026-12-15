"""Informational diagnosis boundary; production plugin implementations follow separately."""
import json
from pathlib import Path
from uuid import uuid4

import pytest
from pydantic import ValidationError

from shared.models.diagnosis import DiagnosisRequest, DiagnosisResult, DiagnosticTestResult, Measurement, TestCoverage as Coverage


@pytest.fixture
def request_data():
    return dict(deployment_id=str(uuid4()), job_id=str(uuid4()), spec_id=str(uuid4()), spec_version=1,
                spec=json.loads(Path('shared/examples/scenarios/s1.json').read_text()),
                failure=dict(status='not_working', checks=[dict(name='registration', passed=False)],
                             vms=[dict(role='all', vmid=130, ip='10.255.32.80')]))


def diagnosed(data):
    return dict(deployment_id=data['deployment_id'], job_id=data['job_id'], spec_id=data['spec_id'],
                spec_version=1, health='unhealthy', outcome='diagnosed', summary='Registration failed',
                cause='Configuration mismatch', evidence=[dict(id='e1', tool='get_checks',
                      output=data['failure']['checks'])], cause_evidence_ids=['e1'])


@pytest.mark.parametrize('roles', [('all',), ('core', 'gnb', 'ue'), ()])
def test_failure_handoff_roundtrip(request_data, roles):
    request_data['failure']['vms'] = [dict(role=r, vmid=130+i, ip=None) for i, r in enumerate(roles)]
    request_data['failure'].update(status='deploy_failed', failed_step='Create VM')
    obj = DiagnosisRequest.model_validate(request_data)
    assert DiagnosisRequest.model_validate_json(obj.model_dump_json()) == obj


def test_informational_result_roundtrip(request_data):
    obj = DiagnosisResult.model_validate(diagnosed(request_data))
    assert DiagnosisResult.model_validate_json(obj.model_dump_json()) == obj
    assert 'proposal' not in obj.model_dump()


@pytest.mark.parametrize('mutation', ['healthy', 'duplicate_vm', 'mixed_roles', 'revision', 'legacy_host'])
def test_invalid_requests(request_data, mutation):
    if mutation == 'healthy': request_data['failure']['status'] = 'ok'
    elif mutation == 'duplicate_vm': request_data['failure']['vms'] *= 2
    elif mutation == 'mixed_roles': request_data['failure']['vms'].append(dict(role='core', vmid=131, ip=None))
    elif mutation == 'revision': request_data['spec_version'] = 2
    else: request_data['failure']['ip'] = '10.255.32.80'
    with pytest.raises(ValidationError): DiagnosisRequest.model_validate(request_data)


@pytest.mark.parametrize('mutation', ['unknown_evidence', 'duplicate_evidence', 'duplicate_ref', 'no_cause', 'proposal', 'command'])
def test_invalid_results(request_data, mutation):
    data = diagnosed(request_data)
    if mutation == 'unknown_evidence': data['cause_evidence_ids'] = ['missing']
    elif mutation == 'duplicate_evidence': data['evidence'] *= 2
    elif mutation == 'duplicate_ref': data['cause_evidence_ids'] *= 2
    elif mutation == 'no_cause': data['cause'] = None
    elif mutation == 'proposal': data['proposal'] = {'reason': 'change plan'}
    else: data['command'] = 'sudo restart'
    with pytest.raises(ValidationError): DiagnosisResult.model_validate(data)


def test_health_check_can_start_from_successful_deployment(request_data):
    request_data.update(purpose='health_check')
    request_data['failure']['status'] = 'ok'
    assert DiagnosisRequest.model_validate(request_data).purpose == 'health_check'


def test_healthy_result_is_explicit_and_has_no_cause(request_data):
    data = diagnosed(request_data)
    data.update(health='healthy', outcome='healthy', cause=None, cause_evidence_ids=[])
    assert DiagnosisResult.model_validate(data).health == 'healthy'
    data['health'] = 'unknown'
    with pytest.raises(ValidationError): DiagnosisResult.model_validate(data)


def test_inconclusive_retains_failed_evidence_without_claiming_cause(request_data):
    data = diagnosed(request_data)
    data.update(outcome='inconclusive', cause=None, cause_evidence_ids=[])
    assert DiagnosisResult.model_validate(data).evidence


@pytest.mark.parametrize('status', ['pass', 'fail', 'unavailable', 'not_applicable', 'not_run', 'partial'])
def test_tool_states_roundtrip(status):
    obj = DiagnosticTestResult(status=status, detail='Tool observation')
    assert DiagnosticTestResult.model_validate_json(obj.model_dump_json()) == obj


@pytest.mark.parametrize('value,unit', [(-1, 'bps'), (float('nan'), 'ms'), (float('inf'), 'bps'), (101, 'percent'), (True, 'count')])
def test_invalid_measurements(value, unit):
    with pytest.raises(ValidationError): Measurement(name='metric', value=value, unit=unit)


def test_throughput_units_and_unavailable_are_not_zero_throughput():
    measured = DiagnosticTestResult(status='pass', detail='TCP observation',
                                   measurements=[Measurement(name='throughput', value=12000000, unit='bps')])
    assert measured.measurements[0].value == 12000000
    with pytest.raises(ValidationError):
        DiagnosticTestResult(status='unavailable', detail='Connection refused', measurements=measured.measurements)


def test_incomplete_coverage_cannot_pass():
    with pytest.raises(ValidationError): Coverage(strategy='ring', requested=2, executed=3)
    with pytest.raises(ValidationError):
        DiagnosticTestResult(status='pass', detail='Incomplete', coverage=Coverage(strategy='ring', requested=3, executed=2))


@pytest.mark.parametrize('tool', ['ping', 'ue_connectivity'])
def test_obsolete_ping_evidence_is_rejected(tool):
    from shared.models.diagnosis import DiagnosisEvidence
    with pytest.raises(ValidationError):
        DiagnosisEvidence(id='e1', tool=tool, output={})


def test_removed_peer_selection_is_not_silently_ignored(request_data):
    request_data['include_peer_checks'] = True
    with pytest.raises(ValidationError):
        DiagnosisRequest.model_validate(request_data)


@pytest.mark.parametrize('output,status', [({}, 'pass'), ({'error': 'unavailable'}, 'pass'), ({'ok': True}, 'unavailable'), ({'ok': True}, 'not_applicable')])
def test_cause_requires_usable_evidence_in_shared_contract(output, status):
    from uuid import uuid4
    from shared.models.diagnosis import DiagnosisResult
    with pytest.raises(ValueError, match='usable evidence'):
        DiagnosisResult(deployment_id=uuid4(), job_id=uuid4(), spec_id=uuid4(), spec_version=1,
            health='unhealthy', outcome='diagnosed', summary='Observed failure', cause='Supported explanation',
            cause_evidence_ids=['e1'], evidence=[dict(id='e1', tool='get_checks', output=output,
                result=dict(status=status, detail='Observation'))])


def test_brief_causes_preserve_multiple_supported_problems(request_data):
    data = diagnosed(request_data)
    data['probable_causes'] = ['AMF is stopped', 'SMF is stopped']
    obj = DiagnosisResult.model_validate(data)
    assert obj.probable_causes == data['probable_causes']
    for outcome in ('healthy', 'inconclusive'):
        invalid = dict(data, outcome=outcome, cause=None, cause_evidence_ids=[])
        with pytest.raises(ValidationError):
            DiagnosisResult.model_validate(invalid)
