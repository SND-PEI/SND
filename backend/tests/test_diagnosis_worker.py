from sqlalchemy.dialects import postgresql
import asyncio
from unittest.mock import AsyncMock, MagicMock
from app.diagnosis_worker import run_next,recover


def factory_for(db):
    context=MagicMock()
    context.__aenter__=AsyncMock(return_value=db)
    context.__aexit__=AsyncMock(return_value=False)
    factory=MagicMock();factory.begin.return_value=context
    return factory


def test_empty_queue_does_not_contact_model():
    db=AsyncMock();db.scalar.return_value=None
    assert asyncio.run(run_next(factory_for(db))) is False
    assert 'SKIP LOCKED' in str(db.scalar.await_args.args[0].compile(dialect=postgresql.dialect()))


def test_recovery_does_not_touch_pending_or_recent_runs():
    db=AsyncMock();rows=MagicMock();rows.__iter__.return_value=iter([])
    db.scalars.return_value=rows
    assert asyncio.run(recover(factory_for(db)))==0
    query=str(db.scalars.await_args.args[0].compile(dialect=postgresql.dialect()))
    assert 'updated_at <' in query and 'SKIP LOCKED' in query


def test_model_override_preserves_skynet_configuration(monkeypatch):
    from app.diagnosis_worker import model_settings
    monkeypatch.setenv('SKYNET_API_KEY','unit-test-key')
    monkeypatch.setenv('PLANNER_MODEL','planner-model')
    monkeypatch.setenv('DIAGNOSIS_MODEL','diagnosis-model')
    settings=model_settings()
    assert settings.model=='diagnosis-model'
    assert settings.api_key.get_secret_value()=='unit-test-key'
    monkeypatch.setenv('DIAGNOSIS_MODEL','')
    assert model_settings().model=='planner-model'
