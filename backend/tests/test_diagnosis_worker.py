from sqlalchemy.dialects import postgresql
import asyncio
from unittest.mock import AsyncMock, MagicMock
from app.diagnosis_worker import run_next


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
