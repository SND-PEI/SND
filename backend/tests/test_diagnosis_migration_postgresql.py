"""Opt-in destructive migration round trip on a SECOND disposable database only."""
import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from backend.tests.database_safety import reset_test_database

URL=os.environ.get('TEST_DIAGNOSIS_MIGRATION_URL')
pytestmark=pytest.mark.skipif(not URL,reason='TEST_DIAGNOSIS_MIGRATION_URL is not set')
PREVIOUS='8d02f41a7c10'


def migrate(direction,target,*,success=True):
    env=os.environ.copy();env['DATABASE_URL']=URL
    result=subprocess.run([sys.executable,'-m','alembic',direction,target],env=env,
        cwd=Path(__file__).resolve().parents[2],capture_output=True,text=True,timeout=30)
    if success:assert result.returncode==0,result.stdout+result.stderr
    else:assert result.returncode!=0 and 'Archive structured diagnoses before downgrade' in result.stderr


def test_legacy_history_survives_upgrade_and_guarded_downgrade():
    # Check before migrations or connections; never use the application's database here.
    name=make_url(URL).database or ''
    primary=make_url(os.environ['TEST_DATABASE_URL']).database if os.environ.get('TEST_DATABASE_URL') else None
    if (not (name.startswith('test_') or name.endswith('_test'))
            or os.environ.get('SND_ALLOW_TEST_DATABASE_RESET')!='1'
            or name==primary):
        raise RuntimeError('A separate disposable migration test database and explicit reset opt-in are required')
    migrate('upgrade','head')
    reset_test_database(URL)
    migrate('downgrade',PREVIOUS)
    ids={key:uuid4() for key in ('owner','job','diagnosis','evidence','fix','spec','deployment','structured')}
    engine=create_engine(URL)
    try:
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO users(id,email,password_hash) VALUES (:owner,'migration@example.test','test')"),ids)
            conn.execute(text("INSERT INTO jobs(id,user_id,type,status) VALUES (:job,:owner,'diagnosis','pending')"),ids)
            conn.execute(text("INSERT INTO diagnoses(id,job_id,cause) VALUES (:diagnosis,:job,'legacy cause')"),ids)
            conn.execute(text("INSERT INTO diagnosis_evidence(id,diagnosis_id,tool,command,output) VALUES (:evidence,:diagnosis,'old','old command','old output')"),ids)
            conn.execute(text("INSERT INTO fix_proposals(id,diagnosis_id,changes,status) VALUES (:fix,:diagnosis,'{}','pending')"),ids)
        migrate('upgrade','head')
        with engine.begin() as conn:
            row=conn.execute(text('SELECT cause,schema_version FROM diagnoses WHERE id=:diagnosis'),ids).one()
            assert tuple(row)==('legacy cause',None)
            assert conn.scalar(text('SELECT payload FROM diagnosis_evidence WHERE id=:evidence'),ids) is None
            assert conn.scalar(text('SELECT command FROM diagnosis_evidence WHERE id=:evidence'),ids)=='old command'
            assert conn.scalar(text('SELECT status FROM fix_proposals WHERE id=:fix'),ids)=='pending'
            conn.execute(text('INSERT INTO network_specs(id,user_id) VALUES (:spec,:owner)'),ids)
            conn.execute(text("INSERT INTO network_spec_versions(spec_id,version,spec_data) VALUES (:spec,1,jsonb_build_object('revision',1))"),ids)
            conn.execute(text("INSERT INTO deployments(id,user_id,spec_id,version,status,error_lines) VALUES (:deployment,:owner,:spec,1,'running','[]')"),ids)
            conn.execute(text("""INSERT INTO diagnoses(id,job_id,schema_version,deployment_id,spec_id,spec_version,status,purpose,include_peer_checks,request_snapshot,cause_evidence_ids)
                VALUES (:structured,:job,'1.0',:deployment,:spec,1,'pending','investigate',false,'{}','[]')"""),ids)
        migrate('downgrade',PREVIOUS,success=False)
        with engine.begin() as conn:
            assert conn.scalar(text('SELECT schema_version FROM diagnoses WHERE id=:structured'),ids)=='1.0'
            conn.execute(text('DELETE FROM diagnoses WHERE id=:structured'),ids)
        migrate('downgrade',PREVIOUS)
        with engine.connect() as conn:
            assert conn.scalar(text('SELECT cause FROM diagnoses WHERE id=:diagnosis'),ids)=='legacy cause'
            assert conn.scalar(text('SELECT output FROM diagnosis_evidence WHERE id=:evidence'),ids)=='old output'
            assert conn.scalar(text('SELECT status FROM fix_proposals WHERE id=:fix'),ids)=='pending'
        migrate('upgrade','head')
    finally:engine.dispose()
