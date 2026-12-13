import io
from datetime import datetime, timezone
from uuid import uuid4
from unittest.mock import AsyncMock

from fastapi.testclient import TestClient
from pypdf import PdfReader
from app.main import app
from app.api.dependencies import authenticated_user
from app.db.session import get_db
from app.services.diagnosis_pdf import build_diagnosis_pdf
from shared.models.diagnosis_record import DiagnosisRecord


def record():
    deployment, job, spec = uuid4(), uuid4(), uuid4()
    return DiagnosisRecord(id=uuid4(), deployment_id=deployment, job_id=job, spec_id=spec,
        spec_version=1, status='succeeded', created_at=datetime.now(timezone.utc), evidence=[],
        result=dict(deployment_id=deployment, job_id=job, spec_id=spec, spec_version=1,
                    outcome='inconclusive', health='unknown', summary='Detailed observation: ação <b>literal</b> & values.\n' + 'Long evidence description. ' * 2000))


def test_report_is_a_readable_paginated_pdf_with_full_text():
    row = record()
    result = build_diagnosis_pdf(row)
    assert result.startswith(b'%PDF-')
    pdf = PdfReader(io.BytesIO(result))
    assert len(pdf.pages) > 1
    text = '\n'.join(page.extract_text() for page in pdf.pages)
    assert 'ação <b>literal</b> & values.' in text
    assert 'Complete stored record' in text
    assert str(row.id) in text
    assert 'Long evidence description.' in text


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
            assert response.headers['content-type'] == 'application/pdf'
            assert response.headers['cache-control'] == 'no-store'
            assert response.headers['content-disposition'].startswith('inline;')
            assert response.content.startswith(b'%PDF-')
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(authenticated_user, None)


def test_multiple_causes_and_final_analysis_follow_the_test_results():
    data = record().model_dump(mode='json')
    evidence = [dict(id=f'e{n}', tool='get_checks', vm_role='all',
        output={'checks': [{'name': 'nf_running', 'target': service, 'passed': False}]},
        result={'status': 'fail', 'detail': f'{service} was observed stopped.'})
        for n, service in enumerate(('AMF', 'SMF'), 1)]
    data['evidence'] = evidence
    data['result'].update(health='unhealthy', outcome='diagnosed', evidence=evidence,
        cause='AMF is stopped. SMF is stopped.', probable_causes=['AMF is stopped', 'SMF is stopped'],
        cause_evidence_ids=['e1', 'e2'], summary='Two independent service failures were observed.\n\nBoth prevent normal session establishment; their underlying causes remain uncertain.')
    row = DiagnosisRecord.model_validate(data)
    pdf = PdfReader(io.BytesIO(build_diagnosis_pdf(row)))
    text = '\n'.join(page.extract_text() for page in pdf.pages)
    assert text.index('Evidence and measurements') < text.rindex('Analysis and interpretation') < text.rindex('Report summary')
    ending = text[text.rindex('Report summary'):]
    assert 'AMF is stopped' in ending and 'SMF is stopped' in ending
    assert 'failed: 2' in ending
