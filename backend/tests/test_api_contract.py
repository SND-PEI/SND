"""HTTP contract checks; no database, Worker, or running server required."""

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.db.session import get_db
from app.api.dependencies import authenticated_user
from types import SimpleNamespace
from app.schemas.network_specs import NetworkSpecVersionResponse

OPERATIONS = [
    ('post', '/auth/register'),
    ('post', '/auth/login'),
    ('post', '/auth/logout'),
    ('get', '/users/me'),
    ('patch', '/users/me'),
    ('delete', '/users/me'),
    ('post', '/conversations'),
    ('get', '/conversations'),
    ('get', '/conversations/{conversation_id}'),
    ('post', '/conversations/{conversation_id}/messages'),
    ('get', '/conversations/{conversation_id}/messages'),
    ('get', '/network-specs/{spec_id}'),
    ('get', '/network-specs/{spec_id}/versions'),
    ('get', '/network-specs/{spec_id}/versions/{version}'),
    ('get', '/network-specs/{spec_id}/versions/{version}/diff'),
    ('post', '/network-specs/{spec_id}/versions/{version}/approve'),
    ('post', '/network-specs/{spec_id}/config-generations'),
    ('get', '/config-generations/{generation_id}'),
    ('get', '/config-generations/{generation_id}/download'),
    ('post', '/deployments'),
    ('get', '/deployments'),
    ('get', '/deployments/{deployment_id}'),
    ('get', '/deployments/{deployment_id}/checks'),
    ('post', '/deployments/{deployment_id}/stop'),
    ('get', '/jobs/{job_id}'),
    ('get', '/jobs/{job_id}/steps'),
    ('post', '/jobs/{job_id}/retry'),
    ('post', '/saved-networks'),
    ('get', '/saved-networks'),
    ('get', '/saved-networks/{network_id}'),
    ('patch', '/saved-networks/{network_id}'),
    ('delete', '/saved-networks/{network_id}'),
    ('get', '/fix-proposals/{proposal_id}'),
    ('post', '/fix-proposals/{proposal_id}/approve'),
    ('post', '/fix-proposals/{proposal_id}/reject'),
    ('post', '/admin/knowledge/documents'),
]


@pytest.fixture(scope='module')
def client():
    # Context manager exercises application startup/shutdown; disable redirects so canonical collection URLs cannot silently pass through a 307 response.
    async def no_database():
        yield None

    app.dependency_overrides[get_db] = no_database
    app.dependency_overrides[authenticated_user] = lambda: SimpleNamespace(id="contract-user")
    try:
        with TestClient(app, follow_redirects=False) as client:
            yield client
    finally:
        app.dependency_overrides.clear()


@pytest.fixture(scope='module')
def openapi(client):
    response = client.get('/openapi.json')
    assert response.status_code == 200
    return response.json()


def test_exact_operation_inventory(openapi):
    actual = {(method, path) for path, methods in openapi['paths'].items() for method in methods}
    expected = {(method, path) for method, path in OPERATIONS} | {('get', '/health')}
    expected |= {('get','/diagnoses/{diagnosis_id}'), ('get','/diagnoses/{diagnosis_id}/report'), ('get','/deployments/{deployment_id}/diagnoses'),
                 ('post','/deployments/{deployment_id}/diagnoses'), ('post','/diagnoses/{diagnosis_id}/cancel')}
    assert actual == expected
    operation_ids = [op['operationId'] for methods in openapi['paths'].values() for op in methods.values()]
    assert len(operation_ids) == len(set(operation_ids))
    assert all(not path.endswith('/') for _, path in actual)
