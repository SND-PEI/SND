"""Repository contract tests using a mocked asynchronous session."""
import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.plugin import Plugin
from app.repositories.plugin_repository import SQLAlchemyPluginRepository


@pytest.fixture
def session():
    return AsyncMock(spec=AsyncSession)


@pytest.fixture
def plugin():
    return Plugin(plugin_id="proxmox-vm", name="Proxmox", description="VM plugin",
                  version="1.0", enabled=False, config={"region": "local"})


@pytest.mark.parametrize("empty", [True, False])
def test_list_enabled(session, plugin, empty):
    plugin.enabled = True
    query_result = MagicMock()
    query_result.scalars.return_value.all.return_value = [] if empty else [plugin]
    session.execute.return_value = query_result
    result = asyncio.run(SQLAlchemyPluginRepository(session).list_enabled())
    assert [item.plugin_id for item in result] == ([] if empty else [plugin.plugin_id])
    statement = session.execute.await_args.args[0]
    assert "plugins.enabled IS true" in str(statement)
    session.commit.assert_not_awaited()


def test_list_enabled_filters_owner_in_sql(session):
    query_result = MagicMock()
    query_result.scalars.return_value.all.return_value = []
    session.execute.return_value = query_result
    asyncio.run(SQLAlchemyPluginRepository(session).list_enabled('diagnosis'))
    statement = session.execute.await_args.args[0]
    assert 'plugins.agent' in str(statement)
    assert 'diagnosis' in statement.compile().params.values()
