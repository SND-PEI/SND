from datetime import datetime, timezone
from uuid import uuid4
from unittest.mock import AsyncMock

from fastapi.testclient import TestClient
from app.main import app
from app.api.dependencies import authenticated_user
from app.db.session import get_db
from app.services.diagnosis_markdown import build_diagnosis_markdown
from shared.models.diagnosis import DiagnosisEvidence
from shared.models.diagnosis_record import DiagnosisRecord


def record():
    deployment, job, spec = uuid4(), uuid4(), uuid4()
    return DiagnosisRecord(id=uuid4(), deployment_id=deployment, job_id=job, spec_id=spec,
        spec_version=1, status='succeeded', created_at=datetime.now(timezone.utc), evidence=[],
        result=dict(deployment_id=deployment, job_id=job, spec_id=spec, spec_version=1,
                    outcome='inconclusive', health='unknown', summary='Detailed observation: café <b>literal</b> & values.\n' + 'Long evidence description. ' * 2000))


def test_report_requires_auth_and_preserves_owner_lookup(monkeypatch):
    async def db():
        yield None
    app.dependency_overrides[get_db] = db
    try:
        with TestClient(app) as client:
            path = f'/diagnoses/{uuid4()}/report'
            assert client.get(path).status_code == 401
            owner = type('Owner', (), {'id': uuid4()})()
            app.dependency_overrides[authenticated_user] = lambda: owner
            get = AsyncMock(return_value=None)
            monkeypatch.setattr('app.api.diagnosis_results.SQLAlchemyDiagnosisRepository.get', get)
            assert client.get(path).status_code == 404
            assert get.await_args.args[0] == owner.id
            row = record()
            get.return_value = row
            response = client.get(f'/diagnoses/{row.id}/report')
            assert response.status_code == 200
            assert response.headers['content-type'] == 'text/markdown; charset=utf-8'
            assert response.headers['cache-control'] == 'no-store'
            assert response.headers['content-disposition'].startswith('inline;')
            assert response.headers['content-disposition'].endswith('.md"')
            assert response.text.startswith('# SND · Diagnosis report')
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(authenticated_user, None)


def test_model_markup_is_literal_and_cannot_break_out_of_json_fences():
    row = record()
    row.evidence = [DiagnosisEvidence(id='e1', tool='read_logs', output={'line': '```'})]
    row.result.summary = '# Fake section\n![pixel](https://example.test/track)\n<script>alert(1)</script>\n```\nend'
    text = build_diagnosis_markdown(row)
    analysis = text[text.rindex('## Analysis and interpretation'):]
    assert r'\# Fake section' in analysis
    assert r'\!\[pixel\](https://example.test/track)' in analysis
    assert r'\<script\>alert(1)\</script\>' in analysis
    assert '\n````json\n' in text  # A longer fence protects embedded backticks in JSON.
    assert '\n````\n' in text
