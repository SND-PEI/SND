"""Migration guards and metadata consistency on a separate disposable database."""
import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from backend.tests.database_safety import reset_test_database

URL = os.environ.get('TEST_DIAGNOSIS_MIGRATION_URL')
pytestmark = pytest.mark.skipif(not URL, reason='TEST_DIAGNOSIS_MIGRATION_URL is not set')
PREVIOUS = 'f719c6a08321'


def migrate(direction, target, *, error=None):
    env = os.environ.copy()
    env['DATABASE_URL'] = URL
    result = subprocess.run([sys.executable, '-m', 'alembic', direction, target], env=env,
        cwd=Path(__file__).resolve().parents[2], capture_output=True, text=True, timeout=30)
    if error:
        assert result.returncode != 0 and error in result.stderr, result.stdout + result.stderr
    else:
        assert result.returncode == 0, result.stdout + result.stderr


def test_minimal_schema_roundtrip_and_data_guards():
    name = make_url(URL).database or ''
    primary = make_url(os.environ['TEST_DATABASE_URL']).database if os.environ.get('TEST_DATABASE_URL') else None
    if not name.startswith('test_') or name == primary or os.environ.get('SND_ALLOW_TEST_DATABASE_RESET') != '1':
        raise RuntimeError('Separate disposable migration database and reset opt-in required')
    migrate('upgrade', 'head')
    reset_test_database(URL)
    migrate('downgrade', PREVIOUS)
    engine = create_engine(URL)
    ids = {key: uuid4() for key in ('owner', 'job', 'diagnosis', 'spec', 'deployment')}
    try:
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO users(id,email,password_hash) VALUES (:owner,'migration@example.test','test')"), ids)
            conn.execute(text("INSERT INTO jobs(id,user_id,type,status) VALUES (:job,:owner,'diagnosis','pending')"), ids)
            conn.execute(text("INSERT INTO diagnoses(id,job_id,cause) VALUES (:diagnosis,:job,'old data')"), ids)
        migrate('upgrade', 'head', error='Archive existing diagnoses and evidence before upgrade')
        with engine.begin() as conn:
            assert conn.scalar(text('SELECT cause FROM diagnoses')) == 'old data'
            conn.execute(text('DELETE FROM diagnoses'))
        migrate('upgrade', 'head')
        with engine.begin() as conn:
            columns = set(conn.scalars(text("SELECT column_name FROM information_schema.columns WHERE table_name='diagnoses'")))
            assert columns == {'id', 'job_id', 'deployment_id', 'created_at', 'result'}
            assert conn.scalar(text("SELECT to_regclass('diagnosis_evidence')")) is None
            conn.execute(text('INSERT INTO network_specs(id,user_id) VALUES (:spec,:owner)'), ids)
            conn.execute(text("INSERT INTO network_spec_versions(spec_id,version,spec_data) VALUES (:spec,1,jsonb_build_object('revision',1))"), ids)
            conn.execute(text("INSERT INTO deployments(id,user_id,spec_id,version,status,error_lines) VALUES (:deployment,:owner,:spec,1,'running','[]')"), ids)
            conn.execute(text("INSERT INTO diagnoses(id,job_id,deployment_id,result) VALUES (:diagnosis,:job,:deployment,'{\"evidence\": []}')"), ids)
        migrate('downgrade', PREVIOUS, error='Archive structured diagnoses before downgrade')
        reset_test_database(URL)
        migrate('downgrade', PREVIOUS)
        migrate('upgrade', 'head')
        # Alembic compares the actual PostgreSQL schema to all ORM metadata.
        env = os.environ.copy(); env['DATABASE_URL'] = URL
        result = subprocess.run([sys.executable, '-m', 'alembic', 'check'], env=env,
            cwd=Path(__file__).resolve().parents[2], capture_output=True, text=True, timeout=30)
        assert result.returncode == 0, result.stdout + result.stderr
    finally:
        engine.dispose()
