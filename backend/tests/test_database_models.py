"""Database model and Alembic smoke tests that do not require PostgreSQL."""
import importlib
import os
from pathlib import Path
import pkgutil
import subprocess
import sys
from typing import get_type_hints

from sqlalchemy.orm import configure_mappers

import app.models
from app.db.base import Base
from shared.interfaces.plugin_repository import PluginRepository
from shared.models.plugin import PluginMetadata


def test_model_imports_and_mappers():
    for module in pkgutil.iter_modules(app.models.__path__):
        importlib.import_module(f"app.models.{module.name}")
    configure_mappers()
    assert "plugins" in Base.metadata.tables
    assert "network_spec_versions" in Base.metadata.tables
    for table in Base.metadata.tables.values():
        for foreign_key in table.foreign_keys:
            assert foreign_key.column is not None


def test_plugin_repository_interface_annotations():
    assert get_type_hints(PluginRepository.get_plugin)["return"] == PluginMetadata | None
    assert get_type_hints(PluginRepository.list_enabled)["return"] == list[PluginMetadata]


def test_alembic_loads_from_project_root():
    root = Path(__file__).resolve().parents[2]
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env["DATABASE_URL"] = "postgresql+psycopg://test:test@localhost/test"
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head", "--sql"],
        cwd=root, env=env, capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
