"""Unsafe database selections must fail before any destructive statement."""
from unittest.mock import MagicMock
import pytest
from backend.tests import database_safety


@pytest.mark.parametrize("name,opt_in", [("snd", "1"), ("production", "1"), ("snd_test", ""), ("test_snd", "0")])
def test_unsafe_reset_never_connects(monkeypatch, name, opt_in):
    engine = MagicMock()
    monkeypatch.setattr(database_safety, "create_engine", engine)
    monkeypatch.setenv("SND_ALLOW_TEST_DATABASE_RESET", opt_in)
    with pytest.raises(RuntimeError):
        database_safety.reset_test_database(f"postgresql+psycopg://localhost/{name}")
    engine.assert_not_called()


def test_actual_database_is_checked_before_truncate(monkeypatch):
    engine = MagicMock()
    connection = engine.begin.return_value.__enter__.return_value
    connection.scalar.return_value = "production"
    monkeypatch.setattr(database_safety, "create_engine", lambda url: engine)
    monkeypatch.setenv("SND_ALLOW_TEST_DATABASE_RESET", "1")
    with pytest.raises(RuntimeError, match="differs"):
        database_safety.reset_test_database("postgresql+psycopg://localhost/snd_test")
    connection.execute.assert_not_called()
    engine.dispose.assert_called_once()
