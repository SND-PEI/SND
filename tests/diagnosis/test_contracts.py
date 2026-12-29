"""The request and result shared by the backend and the agent."""
import json
from pathlib import Path
from uuid import uuid4

import pytest
from pydantic import ValidationError

from shared.models.diagnosis import DiagnosisRequest, DiagnosisResult, DiagnosticTestResult, TestCoverage as Coverage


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


@pytest.mark.parametrize('mutation', ['healthy', 'mixed_roles', 'revision'])
def test_invalid_requests(request_data, mutation):
    if mutation == 'healthy': request_data['failure']['status'] = 'ok'
    elif mutation == 'duplicate_vm': request_data['failure']['vms'] *= 2
    elif mutation == 'mixed_roles': request_data['failure']['vms'].append(dict(role='core', vmid=131, ip=None))
    elif mutation == 'revision': request_data['spec_version'] = 2
    else: request_data['failure']['ip'] = '10.255.32.80'
    with pytest.raises(ValidationError): DiagnosisRequest.model_validate(request_data)


@pytest.mark.parametrize('mutation', ['duplicate_evidence', 'duplicate_ref', 'no_cause'])
def test_invalid_results(request_data, mutation):
    data = diagnosed(request_data)
    if mutation == 'unknown_evidence': data['cause_evidence_ids'] = ['missing']
    elif mutation == 'duplicate_evidence': data['evidence'] *= 2
    elif mutation == 'duplicate_ref': data['cause_evidence_ids'] *= 2
    elif mutation == 'no_cause': data['cause'] = None
    elif mutation == 'proposal': data['proposal'] = {'reason': 'change plan'}
    else: data['command'] = 'sudo restart'
    with pytest.raises(ValidationError): DiagnosisResult.model_validate(data)


def test_incomplete_coverage_cannot_pass():
    with pytest.raises(ValidationError): Coverage(strategy='ring', requested=2, executed=3)
    with pytest.raises(ValidationError):
        DiagnosticTestResult(status='pass', detail='Incomplete', coverage=Coverage(strategy='ring', requested=3, executed=2))
