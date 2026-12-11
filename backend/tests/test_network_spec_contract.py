"""Persistence boundaries share the Planner's v3 contract."""
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.repositories.network_specs import add_version, validated_spec, version_response
from shared.models.network_spec import NetworkSpec


@pytest.fixture
def payload():
    return json.loads((Path(__file__).parents[2] / 'shared/examples/scenarios/s1.json').read_text())


def test_v3_persistence_round_trip_keeps_job_and_units(payload):
    spec = NetworkSpec.model_validate(payload)
    db = SimpleNamespace(add=Mock(), flush=AsyncMock())
    row = asyncio.run(add_version(db, 'spec-id', spec, produced_by_job_id='job-id'))
    assert row.produced_by_job_id == 'job-id'
    assert row.spec_data == spec.model_dump(mode='json')
    assert row.spec_data['virtual_machines'] == payload['virtual_machines']
    assert validated_spec(row) == spec
    assert version_response(SimpleNamespace(status=row.status, spec_data=row.spec_data,
        spec_id='spec-id', created_at=None))['spec'] == row.spec_data
    db.add.assert_called_once_with(row)
    db.flush.assert_awaited_once()


@pytest.mark.parametrize('legacy_fields', [False, True])
def test_v2_is_rejected_at_model_and_stored_spec_boundaries(payload, legacy_fields):
    payload['schema_version'] = '2.0'
    if legacy_fields:
        for vm in payload['virtual_machines']:
            vm['memory_mb'] = vm.pop('memory_mib')
            vm['disk_gb'] = vm.pop('disk_mib') // 1024
    with pytest.raises(ValidationError):
        NetworkSpec.model_validate(payload)
    row = SimpleNamespace(status='validated', spec_data=payload)
    for reader in (validated_spec, version_response):
        with pytest.raises(HTTPException) as error:
            reader(row)
        assert error.value.status_code == 409
        assert error.value.detail == 'Stored specification is invalid'
    assert row.spec_data == payload  # Reading never converts or overwrites history.
