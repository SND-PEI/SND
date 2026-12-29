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


def test_missing_or_stale_index_is_built(runtime, capsys):
    load, build = runtime
    load.side_effect = RagError("RAG index missing, invalid or outdated; run python -m worker.rag.index.")
    assert cli.main([]) == 0
    build.assert_called_once()
    assert "prepared: 17" in capsys.readouterr().out
