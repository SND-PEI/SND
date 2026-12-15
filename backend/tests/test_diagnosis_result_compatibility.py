"""Optional presentation fields must not break immutable result replay."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from app.repositories.diagnosis_repository import SQLAlchemyDiagnosisRepository
from shared.interfaces.diagnosis_repository import DiagnosisConflictError
from shared.models.diagnosis import DiagnosisResult


def test_legacy_completed_result_replays_without_accepting_changes():
    async def scenario():
        deployment, job, spec, owner = (uuid4() for _ in range(4))
        result = DiagnosisResult(deployment_id=deployment, job_id=job, spec_id=spec,
            spec_version=1, health='unknown', outcome='inconclusive', summary='Existing analysis')
        stored = result.model_dump(mode='json')
        stored.pop('probable_causes')  # Written before compact multiple-cause support.
        row = SimpleNamespace(id=uuid4(), deployment_id=deployment, job_id=job, result=stored)
        repo = SQLAlchemyDiagnosisRepository(MagicMock())
        repo._owned = AsyncMock(return_value=row)
        repo._context = AsyncMock(return_value=(SimpleNamespace(status='succeeded'),
            SimpleNamespace(spec_id=spec, version=1)))
        repo._view = AsyncMock(return_value='unchanged view')
        assert await repo.complete(owner, row.id, result) == 'unchanged view'
        assert 'probable_causes' not in row.result
        with pytest.raises(DiagnosisConflictError):
            await repo.complete(owner, row.id, result.model_copy(update={'summary': 'Changed analysis'}))
    asyncio.run(scenario())
