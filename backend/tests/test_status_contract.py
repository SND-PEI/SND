"""Verify the proposed shared enums are enforced and exposed in OpenAPI."""
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.main import app
from app.schemas.deployments import DeploymentResponse
from app.schemas.diagnoses import FixProposalResponse
from app.schemas.jobs import JobResponse, JobStepResponse
from shared.models.statuses import DeploymentStatus, FixProposalStatus, JobStatus, JobStepStatus


PROPOSED_SPEC = json.loads(
    (Path(__file__).resolve().parents[2] / 'shared/examples/scenarios/s1.json').read_text()
)
PROPOSED_SPEC['revision'] = 2
FIX_CHANGES = {
    'deployment_id': '00000000-0000-0000-0000-000000000001',
    'spec_id': '00000000-0000-0000-0000-000000000002',
    'base_version': 1, 'proposed_spec': PROPOSED_SPEC, 'reason': 'Correct the plan',
}

CONTRACTS = [
    (FixProposalResponse, FixProposalStatus, ['pending', 'approved', 'rejected'],
     {'id': 'proposal-1', 'changes': FIX_CHANGES, 'approved_by': None}),
    (JobResponse, JobStatus, ['pending', 'running', 'succeeded', 'failed'],
     {'id': 'job-1', 'type': 'deploy'}),
    (JobStepResponse, JobStepStatus, ['pending', 'running', 'succeeded', 'failed'],
     {'name': 'create VMs', 'error': None}),
    (DeploymentResponse, DeploymentStatus,
     ['pending', 'deploying', 'running', 'failed', 'stopping', 'stopped'],
     {'id': 'deployment-1', 'spec_id': 'spec-1', 'version': 1, 'user_id': 'user-1',
      'startedAt': None, 'stoppedAt': None, 'nodes': []}),
]


@pytest.mark.parametrize('model,enum,values,payload', CONTRACTS)
def test_status_values_validate_and_serialize(model, enum, values, payload):
    assert model.model_fields['status'].annotation is enum
    assert [member.value for member in enum] == values
    for value in values:
        result = model.model_validate({**payload, 'status': value})
        assert isinstance(result.status, enum)
        assert result.model_dump(mode='json')['status'] == value


@pytest.mark.parametrize('model,enum,values,payload', CONTRACTS)
@pytest.mark.parametrize('invalid', ['unknown', 'RUNNING', '', None, 1])
def test_invalid_status_is_rejected(model, enum, values, payload, invalid):
    with pytest.raises(ValidationError) as error:
        model.model_validate({**payload, 'status': invalid})
    assert any(item['loc'] == ('status',) for item in error.value.errors())


@pytest.mark.parametrize('model,enum,values,payload', CONTRACTS)
def test_swagger_exposes_enum_values(model, enum, values, payload):
    schemas = app.openapi()['components']['schemas']
    assert schemas[model.__name__]['properties']['status']['$ref'] == (
        '#/components/schemas/' + enum.__name__
    )
    assert schemas[enum.__name__]['type'] == 'string'
    assert schemas[enum.__name__]['enum'] == values
