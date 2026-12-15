"""HTTP contract checks; no database, Worker, or running server required."""
import json
from pathlib import Path
import re

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.main import app
from app.db.session import get_db
from app.api.dependencies import authenticated_user
from types import SimpleNamespace
from app.schemas.network_specs import NetworkSpecResponse, NetworkSpecVersionResponse
from shared.models.network_spec import NetworkSpec

# Method, path, intended success, response model (array suffix for collections).
OPERATIONS = [
    ('post', '/auth/register', 201, 'UserResponse'),
    ('post', '/auth/login', 200, 'TokenResponse'),
    ('post', '/auth/logout', 204, None),
    ('get', '/users/me', 200, 'UserResponse'),
    ('patch', '/users/me', 200, 'UserResponse'),
    ('delete', '/users/me', 204, None),
    ('post', '/conversations', 201, 'ConversationResponse'),
    ('get', '/conversations', 200, 'ConversationResponse[]'),
    ('get', '/conversations/{conversation_id}', 200, 'ConversationResponse'),
    ('post', '/conversations/{conversation_id}/messages', 202, 'MessageAcceptedResponse'),
    ('get', '/conversations/{conversation_id}/messages', 200, 'MessageResponse[]'),
    ('get', '/network-specs/{spec_id}', 200, 'NetworkSpecResponse'),
    ('get', '/network-specs/{spec_id}/versions', 200, 'NetworkSpecVersionResponse[]'),
    ('get', '/network-specs/{spec_id}/versions/{version}', 200, 'NetworkSpecVersionResponse'),
    ('get', '/network-specs/{spec_id}/versions/{version}/diff', 200, 'NetworkSpecDiffResponse'),
    ('post', '/network-specs/{spec_id}/versions/{version}/approve', 200, 'ApprovalResponse'),
    ('post', '/network-specs/{spec_id}/config-generations', 202, 'JobAcceptedResponse'),
    ('get', '/config-generations/{generation_id}', 200, 'ConfigGenerationResponse'),
    ('get', '/config-generations/{generation_id}/download', 200, 'binary'),
    ('post', '/deployments', 202, 'DeploymentAcceptedResponse'),
    ('get', '/deployments', 200, 'DeploymentResponse[]'),
    ('get', '/deployments/{deployment_id}', 200, 'DeploymentResponse'),
    ('get', '/deployments/{deployment_id}/checks', 200, 'DeploymentCheckResponse[]'),
    ('post', '/deployments/{deployment_id}/stop', 202, 'JobAcceptedResponse'),
    ('get', '/jobs/{job_id}', 200, 'JobResponse'),
    ('get', '/jobs/{job_id}/steps', 200, 'JobStepResponse[]'),
    ('post', '/jobs/{job_id}/retry', 202, 'JobAcceptedResponse'),
    ('post', '/saved-networks', 201, 'SavedNetworkResponse'),
    ('get', '/saved-networks', 200, 'SavedNetworkResponse[]'),
    ('get', '/saved-networks/{network_id}', 200, 'SavedNetworkResponse'),
    ('patch', '/saved-networks/{network_id}', 200, 'SavedNetworkResponse'),
    ('delete', '/saved-networks/{network_id}', 204, None),
    ('get', '/fix-proposals/{proposal_id}', 200, 'FixProposalResponse'),
    ('post', '/fix-proposals/{proposal_id}/approve', 202, 'JobAcceptedResponse'),
    ('post', '/fix-proposals/{proposal_id}/reject', 200, 'FixProposalResponse'),
    ('post', '/admin/knowledge/documents', 202, 'JobAcceptedResponse'),
]

# Method, path, request schema, example body. PATCH fields are optional, bodies aren't.
REQUESTS = [
    ('post', '/auth/register', 'RegisterRequest', {'email': 'user@example.com', 'password': 'long-password'}),
    ('post', '/auth/login', 'LoginRequest', {'email': 'user@example.com', 'password': 'password'}),
    ('patch', '/users/me', 'UpdateUserRequest', {'email': 'updated@example.com'}),
    ('post', '/conversations/{conversation_id}/messages', 'CreateMessageRequest', {'text': 'Create a network'}),
    ('post', '/network-specs/{spec_id}/config-generations', 'CreateConfigGenerationRequest', {'version': 1}),
    ('post', '/deployments', 'CreateDeploymentRequest', {'spec_id': 'spec-1', 'version': 1}),
    ('post', '/saved-networks', 'SaveNetworkRequest', {'name': 'Network', 'spec_id': 'spec-1', 'version': 1}),
    ('patch', '/saved-networks/{network_id}', 'UpdateSavedNetworkRequest', {'name': 'Renamed network'}),
]
IMPLEMENTED = {"/auth", "/users", "/conversations", "/network-specs", "/config-generations", "/jobs", "/saved-networks"}


# Endpoints done inside a prefix that still has 501 placeholders.
IMPLEMENTED_OPERATIONS = {("post", "/deployments"), ("get", "/deployments"), ("get", "/deployments/{deployment_id}"),
                          ("get", "/deployments/{deployment_id}/checks"), ("post", "/deployments/{deployment_id}/stop")}


def implemented(path, method=None):
    return ((method, path) in IMPLEMENTED_OPERATIONS
            or any(path == prefix or path.startswith(prefix + "/") for prefix in IMPLEMENTED))


REQUEST_MAP = {(method, path): (schema, body) for method, path, schema, body in REQUESTS}


def concrete(path):
    return re.sub(r'\{([^}]+)\}', lambda m: '1' if m[1] == 'version' else 'resource-1', path)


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


def test_health_and_swagger(client):
    health = client.get('/health')
    assert health.status_code == 200
    assert health.json() == {'status': 'ok'}
    docs = client.get('/docs')
    assert docs.status_code == 200
    assert 'text/html' in docs.headers['content-type']
    assert 'SwaggerUIBundle' in docs.text
    assert '/openapi.json' in docs.text


def test_exact_operation_inventory(openapi):
    actual = {(method, path) for path, methods in openapi['paths'].items() for method in methods}
    expected = {(method, path) for method, path, _, _ in OPERATIONS} | {('get', '/health')}
    expected |= {('get','/diagnoses/{diagnosis_id}'), ('get','/diagnoses/{diagnosis_id}/report'), ('get','/deployments/{deployment_id}/diagnoses'),
                 ('post','/deployments/{deployment_id}/diagnoses'), ('post','/diagnoses/{diagnosis_id}/cancel')}
    assert actual == expected
    operation_ids = [op['operationId'] for methods in openapi['paths'].values() for op in methods.values()]
    assert len(operation_ids) == len(set(operation_ids))
    assert all(not path.endswith('/') for _, path in actual)


@pytest.mark.parametrize('method,path,status,response_model', OPERATIONS)
def test_openapi_contract(openapi, method, path, status, response_model):
    operation = openapi['paths'][path][method]
    assert operation['summary'] and operation['description'] and operation['tags']
    if not implemented(path, method):
        assert '501' in operation['responses']
    success = operation['responses'][str(status)]
    if status == 204:
        assert 'content' not in success
    elif response_model == 'binary':
        assert set(success['content']) == {'application/zip'}
        assert success['content']['application/zip']['schema']['format'] == 'binary'
    else:
        schema = success['content']['application/json']['schema']
        if response_model.endswith('[]'):
            assert schema['type'] == 'array'
            schema = schema['items']
            response_model = response_model[:-2]
        assert schema['$ref'] == '#/components/schemas/' + response_model
    if (method, path) in REQUEST_MAP:
        request = operation['requestBody']
        assert request['required'] is True
        assert request['content']['application/json']['schema']['$ref'] == (
            '#/components/schemas/' + REQUEST_MAP[method, path][0]
        )
    else:
        assert 'requestBody' not in operation
    parameters = {p['name']: p for p in operation.get('parameters', []) if p['in'] == 'path'}
    assert set(parameters) == set(re.findall(r'\{([^}]+)\}', path))
    for name, parameter in parameters.items():
        assert parameter['required'] is True
        assert parameter['schema']['type'] == ('integer' if name == 'version' else 'string')


@pytest.mark.parametrize('method,path,status,response_model', [op for op in OPERATIONS if not implemented(op[1], op[0])])
def test_valid_requests_reach_placeholder(client, method, path, status, response_model):
    kwargs = {'json': REQUEST_MAP[method, path][1]} if (method, path) in REQUEST_MAP else {}
    response = client.request(method, concrete(path), **kwargs)
    assert response.status_code == 501
    assert response.json() == {'detail': 'Not implemented yet'}


@pytest.mark.parametrize('method,path,schema,body', REQUESTS)
def test_missing_or_malformed_request_body(client, method, path, schema, body):
    for kwargs in ({}, {'json': []}, {'content': '{', 'headers': {'Content-Type': 'application/json'}}):
        response = client.request(method, concrete(path), **kwargs)
        assert response.status_code == 422
        assert isinstance(response.json()['detail'], list)


@pytest.mark.parametrize('method,path,schema,body', [r for r in REQUESTS if r[0] == 'post'])
def test_required_fields(client, method, path, schema, body):
    for missing in body:
        incomplete = {key: value for key, value in body.items() if key != missing}
        response = client.request(method, concrete(path), json=incomplete)
        assert response.status_code == 422
        assert any(error['loc'] == ['body', missing] for error in response.json()['detail'])


@pytest.mark.parametrize('method,path,body', [
    ('post', '/auth/register', {'email': 'invalid', 'password': 'long-password'}),
    ('post', '/auth/register', {'email': 'user@example.com', 'password': 'short'}),
    ('post', '/auth/login', {'email': 'invalid', 'password': 'password'}),
    ('patch', '/users/me', {'email': 'invalid'}),
    ('patch', '/saved-networks/resource-1', {'name': []}),
    ('post', '/conversations/resource-1/messages', {'text': []}),
    ('post', '/network-specs/spec-1/config-generations', {'version': 'invalid'}),
    ('post', '/deployments', {'spec_id': 'spec-1', 'version': 'invalid'}),
    ('post', '/saved-networks', {'name': 'Network', 'spec_id': 'spec-1', 'version': 'invalid'}),
])
def test_invalid_field_values(client, method, path, body):
    assert client.request(method, path, json=body).status_code == 422


@pytest.mark.parametrize('method,path,status,response_model', [op for op in OPERATIONS if '{version}' in op[1]])
def test_invalid_path_version(client, method, path, status, response_model):
    path = concrete(path.replace('{version}', 'invalid'))
    assert client.request(method, path).status_code == 422


@pytest.mark.parametrize('path,schema,field', [
    ('/users/me', 'UpdateUserRequest', 'email'),
    ('/saved-networks/resource-1', 'UpdateSavedNetworkRequest', 'name'),
])
def test_partial_updates(client, openapi, path, schema, field):
    model = openapi['components']['schemas'][schema]
    assert set(model['properties']) == {field}
    assert not model.get('required')


def test_shared_network_spec_is_exposed(openapi):
    assert NetworkSpecResponse.model_fields['spec'].annotation is NetworkSpec
    schemas = openapi['components']['schemas']
    for model in ('NetworkSpecResponse', 'NetworkSpecVersionResponse'):
        assert schemas[model]['properties']['spec']['$ref'] == '#/components/schemas/NetworkSpec'
        assert 'components' not in schemas[model]['properties']
    properties = schemas['NetworkSpec']['properties']
    assert {'revision', 'virtual_machines', 'plmn', 'tac', 'core', 'slices',
            'dnns', 'gnbs', 'ue_groups'} <= set(properties)
    assert not {'network_functions', 'ues'} & set(properties)
    assert properties['schema_version']['const'] == '3.0'
    assert {'plmn', 'tac', 'core', 'dnns', 'ue_groups'} <= set(schemas['NetworkSpec']['required'])


def test_frontend_and_worker_response_fields(openapi):
    schemas = openapi['components']['schemas']
    assert 'id' in schemas['MessageResponse']['required']
    for model in ('ConversationResponse', 'MessageResponse'):
        assert {'spec_id', 'spec_version'} <= set(schemas[model]['properties'])
    assert set(schemas['DeploymentCheckResponse']['properties']) == {'name', 'passed', 'detail', 'target'}
    for model in ('DeploymentResponse', 'JobStepResponse'):
        errors = schemas[model]['properties']['error_lines']
        assert errors['type'] == 'array' and errors['items']['type'] == 'string'
    assert schemas['GeneratedConfigResponse']['properties']['content']['type'] == 'string'
    assert {'spec_id', 'version'} <= set(schemas['ConfigGenerationResponse']['required'])
    assert not {'intent', 'missing_fields'} & set(schemas['JobResponse']['properties'])


@pytest.fixture
def shared_spec_example():
    path = Path(__file__).resolve().parents[2] / 'shared/examples/network_spec.json'
    return json.loads(path.read_text())


@pytest.mark.parametrize('response_model', [NetworkSpecResponse, NetworkSpecVersionResponse])
def test_api_response_accepts_shared_v2_example(response_model, shared_spec_example):
    response = response_model.model_validate({
        'id': 'spec-1', 'status': 'validated',
        'createdAt': '2026-11-15T12:00:00Z', 'spec': shared_spec_example,
    })
    assert isinstance(response.spec, NetworkSpec)
    assert response.model_dump(mode='json')['spec'] == shared_spec_example


@pytest.mark.parametrize('field', ['plmn', 'tac', 'core', 'dnns', 'ue_groups'])
def test_api_response_requires_v2_fields(shared_spec_example, field):
    shared_spec_example.pop(field)
    with pytest.raises(ValidationError) as error:
        NetworkSpecResponse.model_validate({
            'id': 'spec-1', 'status': 'validated',
            'createdAt': '2026-11-15T12:00:00Z', 'spec': shared_spec_example,
        })
    assert any(item['loc'] == ('spec', field) for item in error.value.errors())


@pytest.mark.parametrize('field', ['network_functions', 'ues'])
def test_api_response_rejects_legacy_spec_fields(shared_spec_example, field):
    shared_spec_example[field] = []
    with pytest.raises(ValidationError) as error:
        NetworkSpecResponse.model_validate({
            'id': 'spec-1', 'status': 'validated',
            'createdAt': '2026-11-15T12:00:00Z', 'spec': shared_spec_example,
        })
    assert any(item['loc'] == ('spec', field) and item['type'] == 'extra_forbidden'
               for item in error.value.errors())
