"""Exercise the worker/backend boundary without SSH, a model or PostgreSQL."""
import json
from copy import deepcopy
from pathlib import Path
from uuid import uuid4

import pytest
from pydantic import ValidationError

from shared.models.diagnosis import DiagnosisRequest, DiagnosisResult, FixChanges
from backend.app.schemas.diagnoses import FixProposalResponse


@pytest.fixture
def request_data():
    return dict(deployment_id=str(uuid4()), job_id=str(uuid4()), spec_id=str(uuid4()),
                spec_version=1,
                spec=json.loads(Path('shared/examples/scenarios/s1.json').read_text()),
                failure=dict(status='not_working', failed_step=None,
                             checks=[dict(name='registration', target='ue-1', passed=False)],
                             error_lines=[], vms=[dict(role='all', vmid=130, ip='10.255.32.80')]))


def diagnosed(data):
    spec = deepcopy(data['spec'])
    spec['revision'] = 2
    return dict(deployment_id=data['deployment_id'], job_id=data['job_id'],
                spec_id=data['spec_id'], spec_version=1, outcome='diagnosed',
                summary='Registration failed', cause='Configuration mismatch',
                evidence=[dict(id='e1', tool='get_checks', output=data['failure']['checks'])],
                cause_evidence_ids=['e1'],
                proposal=dict(deployment_id=data['deployment_id'], spec_id=data['spec_id'],
                              base_version=1, proposed_spec=spec, reason='Correct configuration'))


@pytest.mark.parametrize('roles', [('all',), ('core', 'gnb', 'ue'), ()])
def test_failure_handoff_roundtrip(request_data, roles):
    request_data['failure']['vms'] = [dict(role=r, vmid=130+i, ip=None) for i, r in enumerate(roles)]
    request_data['failure']['status'] = 'deploy_failed'
    request_data['failure']['failed_step'] = 'Create VM'
    obj = DiagnosisRequest.model_validate(request_data)
    assert DiagnosisRequest.model_validate_json(obj.model_dump_json()) == obj


def test_runtime_failure_and_proposal_api_roundtrip(request_data):
    DiagnosisRequest.model_validate(request_data)
    result = DiagnosisResult.model_validate(diagnosed(request_data))
    response = FixProposalResponse(id=str(uuid4()), changes=result.proposal, status='pending', approved_by=None)
    assert FixProposalResponse.model_validate_json(response.model_dump_json()) == response


@pytest.mark.parametrize('mutation', ['healthy', 'duplicate_vm', 'mixed_roles', 'revision', 'legacy_host'])
def test_invalid_requests(request_data, mutation):
    if mutation == 'healthy':
        request_data['failure']['status'] = 'ok'
    elif mutation == 'duplicate_vm':
        request_data['failure']['vms'] *= 2
    elif mutation == 'mixed_roles':
        request_data['failure']['vms'].append(dict(role='core', vmid=131, ip=None))
    elif mutation == 'revision':
        request_data['spec_version'] = 2
    else:
        request_data['failure']['ip'] = '10.255.32.80'
    with pytest.raises(ValidationError):
        DiagnosisRequest.model_validate(request_data)


@pytest.mark.parametrize('mutation', ['unknown_evidence', 'duplicate_evidence', 'no_cause', 'wrong_target', 'wrong_spec', 'blank_reason', 'wrong_base', 'wrong_revision', 'command'])
def test_invalid_results(request_data, mutation):
    data = diagnosed(request_data)
    if mutation == 'unknown_evidence':
        data['cause_evidence_ids'] = ['missing']
    elif mutation == 'duplicate_evidence':
        data['evidence'] *= 2
    elif mutation == 'no_cause':
        data['cause'] = None
    elif mutation == 'wrong_target':
        data['proposal']['deployment_id'] = str(uuid4())
    elif mutation == 'wrong_spec':
        data['proposal']['spec_id'] = str(uuid4())
    elif mutation == 'blank_reason':
        data['proposal']['reason'] = '   '
    elif mutation == 'wrong_base':
        data['proposal']['base_version'] = 2
        data['proposal']['proposed_spec']['revision'] = 3
    elif mutation == 'wrong_revision':
        data['proposal']['proposed_spec']['revision'] = 1
    else:
        data['proposal']['command'] = 'sudo restart'
    with pytest.raises(ValidationError):
        DiagnosisResult.model_validate(data)


def test_inconclusive_preserves_evidence_without_claiming_cause(request_data):
    data = diagnosed(request_data)
    data.update(outcome='inconclusive', cause=None, cause_evidence_ids=[], proposal=None)
    assert DiagnosisResult.model_validate(data).evidence
    data['proposal'] = diagnosed(request_data)['proposal']
    with pytest.raises(ValidationError):
        DiagnosisResult.model_validate(data)


def test_replacement_uses_full_v3_validation(request_data):
    data = diagnosed(request_data)['proposal']
    data['proposed_spec']['gnbs'][0]['vm_id'] = 'missing-vm'
    with pytest.raises(ValidationError):
        FixChanges.model_validate(data)


def test_health_check_can_start_from_successful_deployment(request_data):
    request_data.update(purpose='health_check')
    request_data['failure']['status'] = 'ok'
    assert DiagnosisRequest.model_validate(request_data).purpose == 'health_check'


def test_healthy_result_is_explicit_and_has_no_correction(request_data):
    data = diagnosed(request_data)
    data.update(health='healthy', outcome='healthy', cause=None, cause_evidence_ids=[], proposal=None)
    assert DiagnosisResult.model_validate(data).health == 'healthy'
    data['proposal'] = diagnosed(request_data)['proposal']
    with pytest.raises(ValidationError):
        DiagnosisResult.model_validate(data)
    data.update(proposal=None, health='unknown')
    with pytest.raises(ValidationError):
        DiagnosisResult.model_validate(data)
