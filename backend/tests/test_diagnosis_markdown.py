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
                    outcome='inconclusive', health='unknown', summary='Detailed observation: ação <b>literal</b> & values.\n' + 'Long evidence description. ' * 2000))


def test_report_is_markdown_with_full_unicode_text_and_literal_markup():
    row = record()
    result = build_diagnosis_markdown(row)
    assert result.startswith('# SND · Diagnosis report')
    text = result
    assert r'ação \<b\>literal\</b\> & values.' in text
    assert 'Complete stored record' not in text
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
            assert response.headers['content-type'] == 'text/markdown; charset=utf-8'
            assert response.headers['cache-control'] == 'no-store'
            assert response.headers['content-disposition'].startswith('inline;')
            assert response.headers['content-disposition'].endswith('.md"')
            assert response.text.startswith('# SND · Diagnosis report')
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
    text = build_diagnosis_markdown(row)
    assert text.index('Evidence and measurements') < text.rindex('Analysis and interpretation') < text.rindex('Report summary')
    ending = text[text.rindex('Report summary'):]
    assert 'AMF is stopped' in ending and 'SMF is stopped' in ending
    assert 'failed: 2' in ending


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


def test_plain_download_preserves_timestamps_addresses_and_prose():
    row = record()
    row.created_at = datetime(2026, 12, 14, 14, 52, 20, 282804, tzinfo=timezone.utc)
    row.result.summary = 'AMF stopped at 10.0.0.5 (pid 123). A+B; core-service; 1.5 Mbps.'
    text = build_diagnosis_markdown(row)
    assert 'Created: 2026-12-14T14:52:20.282804+00:00' in text
    assert f'Diagnosis: {row.id}' in text
    assert row.result.summary in text
    assert 'Network: undetermined.' in text
    assert 'Network: unknown' not in text


def test_line_markers_are_escaped_without_escaping_inline_punctuation():
    row = record()
    row.result.summary = '# Heading\n## Heading\n- item\n+ item\n1. item\n2) item\n---\n> quote\n\nAMF - stopped + SMF (pid 1).'
    text = build_diagnosis_markdown(row)
    analysis = text[text.index('## Analysis and interpretation'):]
    for line in [r'\# Heading', r'\## Heading', r'\- item', r'\+ item', r'1\. item', r'2\) item', r'\---', r'\> quote']:
        assert line in analysis
    assert 'AMF - stopped + SMF (pid 1).' in analysis


def test_each_evidence_payload_is_exported_once():
    row = record()
    row.evidence = [DiagnosisEvidence(id='e1', tool='read_logs', output={'line': 'unique-log-payload'})]
    row.result.evidence = row.evidence
    text = build_diagnosis_markdown(row)
    assert text.count('unique-log-payload') == 1
    assert text.count('### Evidence e1') == 1
    assert 'Complete stored record' not in text
