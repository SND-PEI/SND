"""API workflows against a migrated disposable PostgreSQL database.

TEST_DATABASE_URL must name a disposable test database; explicit reset opt-in is required.
"""
import asyncio
from datetime import datetime, timedelta, timezone
import io
import json
import os
from pathlib import Path
import uuid
import zipfile

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from sqlalchemy.pool import NullPool

from backend.tests.database_safety import reset_test_database
from app.main import app
from app.models.auth_session import AuthSession
from app.models.user import User
from app.models.network_spec import NetworkSpecModel, NetworkSpecVersion
from app.models.job import Job
from app.models.configuration import GeneratedConfig
from app.repositories.network_specs import add_version
from shared.models.network_spec import NetworkSpec

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL is not set")


@pytest.fixture
def api(monkeypatch):
    reset_test_database(URL)
    async_engine = create_async_engine(URL, poolclass=NullPool)
    factory = async_sessionmaker(async_engine, expire_on_commit=False)
    monkeypatch.setattr("app.db.session.session_factory", lambda: factory)
    monkeypatch.setattr("app.api.configurations.session_factory", lambda: factory)
    with TestClient(app) as client:
        yield client, factory
    asyncio.run(async_engine.dispose())


def run(factory, action):
    async def execute():
        async with factory.begin() as db:
            return await action(db)
    return asyncio.run(execute())


def account(client, email=None):
    email = email or f"{uuid.uuid4()}@example.com"
    registered = client.post("/auth/register", json={"email": email, "password": "a-long-password"})
    assert registered.status_code == 201, registered.text
    logged_in = client.post("/auth/login", json={"email": email, "password": "a-long-password"})
    assert logged_in.status_code == 200, logged_in.text
    return registered.json(), {"Authorization": "Bearer " + logged_in.json()["access_token"]}


def seed_plan(client, factory, headers, *, version=1, status="validated"):
    conversation = client.post("/conversations", headers=headers).json()["id"]
    job = client.post(f"/conversations/{conversation}/messages", headers=headers,
                      json={"text": "Create a network"}).json()["job_id"]
    data = json.loads((Path(__file__).parents[2] / "shared/examples/scenarios/s1.json").read_text())
    data["revision"] = version
    async def insert(db):
        planning = await db.get(Job, uuid.UUID(job))
        spec = NetworkSpecModel(user_id=planning.user_id, conversation_id=uuid.UUID(conversation))
        db.add(spec)
        await db.flush()
        row = await add_version(db, spec.id, NetworkSpec.model_validate(data), produced_by_job_id=planning.id)
        row.status = status
        return str(spec.id)
    return run(factory, insert), data, job


def test_authentication_revocation_expiry_and_conflicts(api):
    client, factory = api
    user, headers = account(client, "User@example.com")
    assert client.get("/users/me").status_code == 401
    assert client.get("/users/me", headers=headers).json() == user
    assert client.post("/auth/register", json={"email": "USER@example.com", "password": "a-long-password"}).status_code == 409
    assert client.post("/auth/login", json={"email": "user@example.com", "password": "wrong"}).status_code == 401
    assert client.post("/auth/login", json={"email": "missing@example.com", "password": "wrong"}).status_code == 401
    async def inspect(db):
        row = await db.get(User, uuid.UUID(user["id"]))
        session = await db.scalar(select(AuthSession))
        assert row.password_hash.startswith("$argon2id$")
        assert session.token_hash != headers["Authorization"].removeprefix("Bearer ")
    run(factory, inspect)
    assert client.patch("/users/me", headers=headers, json={}).status_code == 200
    assert client.patch("/users/me", headers=headers, json={"email": None}).status_code == 422
    assert client.patch("/users/me", headers=headers, json={"email": "changed@example.com"}).status_code == 200
    assert client.post("/auth/logout", headers=headers).status_code == 204
    assert client.get("/users/me", headers=headers).status_code == 401
    token = client.post("/auth/login", json={"email": "changed@example.com", "password": "a-long-password"}).json()["access_token"]
    async def expire(db):
        session = await db.scalar(select(AuthSession))
        session.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    run(factory, expire)
    assert client.get("/users/me", headers={"Authorization": "Bearer " + token}).status_code == 401


def test_transactions_ownership_messages_and_account_deletion(api):
    client, factory = api
    user, headers = account(client)
    other, other_headers = account(client)
    conflict = client.patch("/users/me", headers=headers, json={"email": other["email"]})
    assert conflict.status_code == 409
    assert "password_hash" not in conflict.text and "UPDATE" not in conflict.text
    assert client.get("/users/me", headers=headers).json()["email"] == user["email"]
    conversation = client.post("/conversations", headers=headers).json()["id"]
    assert len(client.get("/conversations", headers=headers).json()) == 1
    assert client.get("/conversations", headers=other_headers).json() == []
    assert client.get(f"/conversations/{conversation}", headers=other_headers).status_code == 404
    assert client.post(f"/conversations/{conversation}/messages", headers=headers, json={"text": "  "}).status_code == 422
    response = client.post(f"/conversations/{conversation}/messages", headers=headers, json={"text": "Build S1"})
    assert response.status_code == 202
    job = response.json()["job_id"]
    assert client.get(f"/jobs/{job}", headers=headers).json()["status"] == "pending"
    assert client.get(f"/jobs/{job}/steps", headers=headers).json() == []
    assert client.get(f"/jobs/{job}", headers=other_headers).status_code == 404
    assert client.post(f"/conversations/{conversation}/messages", headers=headers, json={"text": "Add more phones"}).status_code == 202
    assert [m["text"] for m in client.get(f"/conversations/{conversation}/messages", headers=headers).json()] == ["Build S1", "Add more phones"]
    assert client.get(f"/conversations/{conversation}/messages", headers=other_headers).status_code == 404
    assert client.get("/conversations/not-a-uuid", headers=headers).status_code == 404
    assert client.delete("/users/me", headers=headers).status_code == 409
    assert client.get("/users/me", headers=headers).status_code == 200
    assert client.delete("/users/me", headers=other_headers).status_code == 204
    assert client.get("/users/me", headers=other_headers).status_code == 401


def test_exact_versions_approval_diff_and_ownership(api):
    client, factory = api
    _, headers = account(client)
    _, other = account(client)
    spec, data, job = seed_plan(client, factory, headers, status="draft")
    base = f"/network-specs/{spec}"
    assert client.post(base + "/versions/1/approve", headers=headers).status_code == 409
    assert client.post(base + "/config-generations", headers=headers, json={"version": 1}).status_code == 409
    async def validate_and_revise(db):
        row = await db.get(NetworkSpecVersion, (uuid.UUID(spec), 1))
        row.status = "validated"
        data2 = {**data, "revision": 2}
        await add_version(db, uuid.UUID(spec), NetworkSpec.model_validate(data2), produced_by_job_id=uuid.UUID(job))
    run(factory, validate_and_revise)
    assert client.post(base + "/versions/1/approve", headers=headers).json()["approved"] is True
    assert client.post(base + "/versions/1/approve", headers=headers).status_code == 200
    assert client.get(base, headers=headers).json()["spec"]["revision"] == 2
    assert client.get(base + "/versions/1", headers=headers).json()["status"] == "approved"
    assert client.get(base + "/versions/2", headers=headers).json()["status"] == "validated"
    assert len(client.get(base + "/versions", headers=headers).json()) == 2
    assert client.get(base + "/versions/2/diff", headers=headers).json()["changes"] == [
        {"field": "revision", "before": 1, "after": 2}]
    for suffix in ("", "/versions", "/versions/1", "/versions/1/diff"):
        assert client.get(base + suffix, headers=other).status_code == 404
    assert client.post(base + "/versions/1/approve", headers=other).status_code == 404
    assert client.get(base + "/versions/9", headers=headers).status_code == 404
    async def duplicate(db):
        await add_version(db, uuid.UUID(spec), NetworkSpec.model_validate(data))
    from sqlalchemy.exc import IntegrityError
    with pytest.raises(IntegrityError):
        run(factory, duplicate)


def test_generation_download_and_saved_snapshot(api):
    client, factory = api
    _, headers = account(client)
    _, other = account(client)
    spec, data, _ = seed_plan(client, factory, headers)
    response = client.post(f"/network-specs/{spec}/config-generations", headers=headers, json={"version": 1})
    assert response.status_code == 202, response.text
    job_id = response.json()["job_id"]
    job = client.get(f"/jobs/{job_id}", headers=headers).json()
    assert job["status"] == "succeeded", job
    generation = job["generation_id"]
    base = f"/config-generations/{generation}"
    result = client.get(base, headers=headers)
    assert result.status_code == 200
    assert result.json()["version"] == 1
    download = client.get(base + "/download", headers=headers)
    assert download.status_code == 200 and download.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(download.content)) as archive:
        assert "README.md" in archive.namelist()
        for config in result.json()["configurations"]:
            assert archive.read(config["path"].lstrip("/")).decode() == config["content"]
    assert client.get(base, headers=other).status_code == 404
    assert client.get(base + "/download", headers=other).status_code == 404
    saved = client.post("/saved-networks", headers=headers, json={"name": "S1", "spec_id": spec, "version": 1})
    assert saved.status_code == 201, saved.text
    network = saved.json()
    assert network["user_request"] == "Create a network"
    assert network["configurations"] == result.json()["configurations"]
    url = "/saved-networks/" + network["id"]
    assert len(client.get("/saved-networks", headers=headers).json()) == 1
    assert client.get("/saved-networks", headers=other).json() == []
    assert client.get(url, headers=other).status_code == 404
    assert client.patch(url, headers=other, json={"name": "Other"}).status_code == 404
    assert client.delete(url, headers=other).status_code == 404
    assert client.patch(url, headers=headers, json={"name": None}).status_code == 422
    assert client.patch(url, headers=headers, json={}).status_code == 200
    assert client.patch(url, headers=headers, json={"name": "Renamed"}).json()["name"] == "Renamed"
    assert client.delete(url, headers=headers).status_code == 204
    assert client.get(url, headers=headers).status_code == 404
    assert client.get(base, headers=headers).status_code == 200
    assert client.get(f"/network-specs/{spec}", headers=headers).status_code == 200


def test_generation_failure_is_persisted(api, monkeypatch):
    client, factory = api
    _, headers = account(client)
    spec, _, _ = seed_plan(client, factory, headers)
    def fail(data):
        raise RuntimeError("internal details")
    monkeypatch.setattr("app.api.configurations.generate_files", fail)
    response = client.post(f"/network-specs/{spec}/config-generations", headers=headers, json={"version": 1})
    assert response.status_code == 202
    job_id = response.json()["job_id"]
    job = client.get(f"/jobs/{job_id}", headers=headers).json()
    assert job["status"] == "failed"
    step = client.get(f"/jobs/{job_id}/steps", headers=headers).json()[0]
    assert step["status"] == "failed"
    assert "internal details" not in str(step)
    assert client.get(f"/config-generations/{job['generation_id']}/download", headers=headers).status_code == 409
    async def count_files(db):
        return list(await db.scalars(select(GeneratedConfig)))
    assert run(factory, count_files) == []


def test_unavailable_artifacts_and_unvalidated_stored_data(api):
    client, factory = api
    _, headers = account(client)
    spec, _, _ = seed_plan(client, factory, headers)
    job_id = client.post(f"/network-specs/{spec}/config-generations", headers=headers,
                         json={"version": 1}).json()["job_id"]
    generation_id = client.get(f"/jobs/{job_id}", headers=headers).json()["generation_id"]
    async def remove_files(db):
        from sqlalchemy import delete
        await db.execute(delete(GeneratedConfig).where(GeneratedConfig.generation_id == uuid.UUID(generation_id)))
    run(factory, remove_files)
    for suffix in ("", "/download"):
        response = client.get(f"/config-generations/{generation_id}" + suffix, headers=headers)
        assert response.status_code == 409
        assert response.json()["detail"] == "Generated artifacts are unavailable"
    async def corrupt_spec(db):
        row = await db.get(NetworkSpecVersion, (uuid.UUID(spec), 1))
        row.spec_data = {"revision": 1}
    run(factory, corrupt_spec)
    assert client.get(f"/network-specs/{spec}", headers=headers).status_code == 409
    assert client.post(f"/network-specs/{spec}/versions/1/approve", headers=headers).status_code == 409
    assert client.post(f"/network-specs/{spec}/config-generations", headers=headers, json={"version": 1}).status_code == 409


def test_concurrent_revision_writes_preserve_the_winner(api):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from sqlalchemy.exc import IntegrityError
    client, factory = api
    _, headers = account(client)
    spec, data, _ = seed_plan(client, factory, headers)
    barrier = Barrier(2)
    def insert():
        barrier.wait(timeout=5)
        async def action(db):
            await add_version(db, uuid.UUID(spec), NetworkSpec.model_validate({**data, "revision": 2}))
        try:
            run(factory, action)
            return "created"
        except IntegrityError:
            return "conflict"
    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(lambda _: insert(), range(2)))
    assert sorted(outcomes) == ["conflict", "created"]
    versions = client.get(f"/network-specs/{spec}/versions", headers=headers).json()
    assert [v["spec"]["revision"] for v in versions] == [1, 2]


def test_legacy_spec_cannot_be_read_approved_or_rendered(api):
    client, factory = api
    _, headers = account(client)
    spec, data, _ = seed_plan(client, factory, headers)
    legacy = {**data, 'schema_version': '2.0'}
    legacy['virtual_machines'] = [
        {**{k: v for k, v in vm.items() if k not in {'memory_mib', 'disk_mib'}},
         'memory_mb': vm['memory_mib'], 'disk_gb': vm['disk_mib'] // 1024}
        for vm in data['virtual_machines']
    ]
    async def store_legacy(db):
        row = await db.get(NetworkSpecVersion, (uuid.UUID(spec), 1))
        row.spec_data = legacy
    run(factory, store_legacy)
    base = f'/network-specs/{spec}'
    for path in (base, base + '/versions', base + '/versions/1'):
        response = client.get(path, headers=headers)
        assert response.status_code == 409
    assert client.post(base + '/versions/1/approve', headers=headers).status_code == 409
    assert client.post(base + '/config-generations', headers=headers,
                       json={'version': 1}).status_code == 409
    async def unchanged(db):
        row = await db.get(NetworkSpecVersion, (uuid.UUID(spec), 1))
        assert row.spec_data == legacy
        assert row.status == 'validated'
        assert row.approved_at is None
    run(factory, unchanged)


def test_one_active_deployment_per_version(api):
    from app.models.deployment import Deployment
    client, factory = api
    _, headers = account(client)
    spec_id, _, _ = seed_plan(client, factory, headers)
    assert client.post(f"/network-specs/{spec_id}/versions/1/approve", headers=headers).status_code == 200
    body = {"spec_id": spec_id, "version": 1}
    first = client.post("/deployments", headers=headers, json=body)
    assert first.status_code == 202, first.text
    assert client.post("/deployments", headers=headers, json=body).status_code == 409  # double click
    async def stop(db):
        (await db.get(Deployment, uuid.UUID(first.json()["deployment_id"]))).status = "stopped"
    run(factory, stop)
    assert client.post("/deployments", headers=headers, json=body).status_code == 202
