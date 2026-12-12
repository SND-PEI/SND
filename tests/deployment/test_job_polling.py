"""Idle polling must not start an async Diagnosis runtime just for recovery."""
from unittest.mock import MagicMock

import pytest

from worker import jobs


def test_idle_worker_recovers_once_without_starting_diagnosis(monkeypatch):
    class EndPolling(Exception):
        pass

    session = MagicMock()
    session.__enter__.return_value = session
    recover = MagicMock()
    diagnosis = MagicMock()
    claim = MagicMock(side_effect=[None, None, EndPolling])
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://unused/test_jobs")
    monkeypatch.setattr(jobs, "load_dotenv", lambda *a, **kw: None)
    monkeypatch.setattr(jobs, "create_engine", MagicMock())
    monkeypatch.setattr(jobs, "Session", MagicMock(return_value=session))
    monkeypatch.setattr(jobs, "recover", recover)
    monkeypatch.setattr(jobs, "take_job", claim)
    monkeypatch.setattr(jobs, "run_diagnosis_job", diagnosis)
    monkeypatch.setattr(jobs.time, "sleep", lambda seconds: None)

    with pytest.raises(EndPolling):
        jobs.main()

    recover.assert_called_once_with(session)
    diagnosis.assert_not_called()
    assert claim.call_count == 3
