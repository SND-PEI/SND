from unittest.mock import Mock

import pytest

from worker.rag import index as cli
from worker.rag.runtime import RagError


@pytest.fixture
def runtime(monkeypatch):
    settings = Mock(name="settings")
    monkeypatch.setattr(cli, "load_dotenv", lambda *a, **k: None)
    monkeypatch.setattr(cli.RagSettings, "from_env", classmethod(lambda cls: settings))
    load, build = Mock(), Mock(return_value=17)
    monkeypatch.setattr(cli, "load_index", load)
    monkeypatch.setattr(cli, "build_index", build)
    return load, build


def test_up_to_date_index_is_kept_without_calling_the_api(runtime, capsys):
    load, build = runtime
    load.return_value = Mock(chunks=[object()] * 17)
    assert cli.main([]) == 0
    build.assert_not_called()
    assert "up to date: 17" in capsys.readouterr().out


def test_missing_or_stale_index_is_built(runtime, capsys):
    load, build = runtime
    load.side_effect = RagError("RAG index missing, invalid or outdated; run python -m worker.rag.index.")
    assert cli.main([]) == 0
    build.assert_called_once()
    assert "prepared: 17" in capsys.readouterr().out


def test_force_rebuilds_without_checking(runtime):
    load, build = runtime
    assert cli.main(["--force"]) == 0
    load.assert_not_called()
    build.assert_called_once()


def test_build_failure_returns_1(runtime, capsys):
    load, build = runtime
    load.side_effect = RagError("stale")
    build.side_effect = RagError("Could not build RAG index; verify embedding service and index path.")
    assert cli.main([]) == 1
    assert "Could not build RAG index" in capsys.readouterr().err


def test_unknown_argument_is_refused(runtime):
    load, build = runtime
    assert cli.main(["--rebuild"]) == 2
    load.assert_not_called()
    build.assert_not_called()
