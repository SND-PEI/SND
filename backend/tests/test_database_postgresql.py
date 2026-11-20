"""Opt-in tests against a migrated, disposable PostgreSQL database.

Set TEST_DATABASE_URL to a postgresql+psycopg URL after alembic upgrade head.
All test data is rolled back.
"""
import asyncio
import os
import uuid

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.models.network_spec import NetworkSpecModel, NetworkSpecVersion
from app.models.plugin import Plugin
from app.models.user import User
from app.repositories.plugin_repository import SQLAlchemyPluginRepository

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL is not set")


@pytest.mark.parametrize("data,valid", [
    ({"revision": 1}, True), ({}, False), ({"revision": None}, False),
    ({"revision": "1"}, False), ({"revision": 2}, False),
    ({"revision": 1.5}, False), ({"revision": -1}, False),
    ({"revision": "invalid"}, False), ([], False),
])
def test_revision_constraint(data, valid):
    engine = create_engine(URL)
    try:
        with engine.connect() as conn:
            transaction = conn.begin()
            try:
                user_id, spec_id = uuid.uuid4(), uuid.uuid4()
                conn.execute(User.__table__.insert().values(
                    id=user_id, email=f"{user_id}@example.test", password_hash="test"))
                conn.execute(NetworkSpecModel.__table__.insert().values(id=spec_id, user_id=user_id))
                statement = NetworkSpecVersion.__table__.insert().values(
                    spec_id=spec_id, version=1, spec_data=data)
                if valid:
                    conn.execute(statement)
                else:
                    with pytest.raises(DBAPIError):
                        conn.execute(statement)
            finally:
                transaction.rollback()
    finally:
        engine.dispose()


def test_repository_postgresql_transactions():
    async def scenario():
        engine = create_async_engine(URL)
        plugin_id = f"test-{uuid.uuid4()}"
        try:
            async with AsyncSession(engine, expire_on_commit=False) as session:
                session.add(Plugin(plugin_id=plugin_id, name="Test", description="Test plugin",
                                   version="1", enabled=False, config={"nested": {"value": 1}}))
                await session.flush()
                repo = SQLAlchemyPluginRepository(session)
                assert (await repo.get_plugin(plugin_id)).config == {"nested": {"value": 1}}
                assert plugin_id not in {p.plugin_id for p in await repo.list_enabled()}
                assert (await repo.set_enabled(plugin_id, True)).enabled is True
                assert plugin_id in {p.plugin_id for p in await repo.list_enabled()}
                assert (await repo.set_enabled(plugin_id, False)).enabled is False
                assert await repo.get_plugin("missing-test-plugin") is None
                assert await repo.set_enabled("missing-test-plugin", True) is None
                await session.rollback()
            async with AsyncSession(engine) as session:
                assert await SQLAlchemyPluginRepository(session).get_plugin(plugin_id) is None
        finally:
            await engine.dispose()
    asyncio.run(scenario())
