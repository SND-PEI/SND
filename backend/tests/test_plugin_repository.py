"""Repository contract tests using a mocked asynchronous session."""
import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.plugin import Plugin
from app.repositories.plugin_repository import SQLAlchemyPluginRepository
from shared.models.plugin import PluginMetadata


@pytest.fixture
def session():
    return AsyncMock(spec=AsyncSession)


@pytest.fixture
def plugin():
    return Plugin(plugin_id="proxmox-vm", name="Proxmox", description="VM plugin",
                  version="1.0", enabled=False, config={"region": "local"})


def test_get_plugin(session, plugin):
    session.get.return_value = plugin
    result = asyncio.run(SQLAlchemyPluginRepository(session).get_plugin(plugin.plugin_id))
    assert isinstance(result, PluginMetadata)
    assert result.plugin_id == plugin.plugin_id
    assert result.config == {"region": "local"}
    assert result.enabled is False
    session.get.assert_awaited_once_with(Plugin, plugin.plugin_id)
    session.commit.assert_not_awaited()


def test_missing_plugin(session):
    session.get.return_value = None
    repo = SQLAlchemyPluginRepository(session)
    assert asyncio.run(repo.get_plugin("missing")) is None
    assert asyncio.run(repo.set_enabled("missing", True)) is None
    session.flush.assert_not_awaited()
    session.refresh.assert_not_awaited()
    session.commit.assert_not_awaited()


@pytest.mark.parametrize("enabled", [True, False])
def test_set_enabled(session, plugin, enabled):
    plugin.enabled = not enabled
    session.get.return_value = plugin
    result = asyncio.run(SQLAlchemyPluginRepository(session).set_enabled(plugin.plugin_id, enabled))
    assert result.enabled is enabled
    assert plugin.enabled is enabled
    session.flush.assert_awaited_once_with()
    session.refresh.assert_awaited_once_with(plugin)
    session.commit.assert_not_awaited()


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
