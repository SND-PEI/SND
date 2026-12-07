"""Persist structured informative Diagnosis attempts; retain legacy rows unchanged."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "c1a8b7d29031"
down_revision = "8d02f41a7c10"
branch_labels = None
depends_on = None


def upgrade():
    op.create_unique_constraint("uq_deployments_diagnosis_context", "deployments", ["id", "spec_id", "version"])
    op.add_column("diagnoses", sa.Column('schema_version', sa.String(10), nullable=True))
    op.add_column("diagnoses", sa.Column('deployment_id', sa.UUID(), nullable=True))
    op.add_column("diagnoses", sa.Column('spec_id', sa.UUID(), nullable=True))
    op.add_column("diagnoses", sa.Column('spec_version', sa.Integer(), nullable=True))
    op.add_column("diagnoses", sa.Column('status', sa.String(20), nullable=True))
    op.add_column("diagnoses", sa.Column('purpose', sa.String(20), nullable=True))
    op.add_column("diagnoses", sa.Column('include_peer_checks', sa.Boolean(), nullable=True))
    op.add_column("diagnoses", sa.Column('request_snapshot', postgresql.JSONB(), nullable=True))
    op.add_column("diagnoses", sa.Column('health', sa.String(20), nullable=True))
    op.add_column("diagnoses", sa.Column('outcome', sa.String(20), nullable=True))
    op.add_column("diagnoses", sa.Column('summary', sa.Text(), nullable=True))
    op.add_column("diagnoses", sa.Column('cause_evidence_ids', postgresql.JSONB(), nullable=True))
    op.add_column("diagnoses", sa.Column('error_code', sa.String(30), nullable=True))
    op.add_column("diagnoses", sa.Column('started_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column("diagnoses", sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True))
    op.create_foreign_key("fk_diagnoses_deployment_id", "diagnoses", "deployments", ["deployment_id"], ["id"])
    op.create_foreign_key("fk_diagnoses_spec_revision", "diagnoses", "network_spec_versions", ["spec_id", "spec_version"], ["spec_id", "version"])
    op.create_foreign_key("fk_diagnoses_deployment_revision", "diagnoses", "deployments", ["deployment_id", "spec_id", "spec_version"], ["id", "spec_id", "version"])
    op.create_check_constraint('ck_diagnoses_context', "diagnoses", """(schema_version IS NULL AND deployment_id IS NULL AND spec_id IS NULL AND spec_version IS NULL
AND status IS NULL AND purpose IS NULL AND include_peer_checks IS NULL AND request_snapshot IS NULL
AND health IS NULL AND outcome IS NULL AND summary IS NULL AND cause_evidence_ids IS NULL
AND error_code IS NULL AND started_at IS NULL AND finished_at IS NULL)
OR (schema_version IS NOT NULL AND schema_version = '1.0' AND deployment_id IS NOT NULL
AND spec_id IS NOT NULL AND spec_version IS NOT NULL AND spec_version > 0
AND status IS NOT NULL AND status IN ('pending','running','succeeded','failed','cancelled')
AND purpose IS NOT NULL AND purpose IN ('investigate','health_check')
AND include_peer_checks IS NOT NULL AND request_snapshot IS NOT NULL AND jsonb_typeof(request_snapshot) = 'object'
AND cause_evidence_ids IS NOT NULL AND jsonb_typeof(cause_evidence_ids) = 'array')""")
    op.create_check_constraint('ck_diagnoses_lifecycle', "diagnoses", """schema_version IS NULL OR (
(status = 'pending' AND started_at IS NULL AND finished_at IS NULL)
OR (status = 'running' AND started_at IS NOT NULL AND finished_at IS NULL)
OR (status = 'succeeded' AND started_at IS NOT NULL AND finished_at IS NOT NULL)
OR (status IN ('failed','cancelled') AND finished_at IS NOT NULL))""")
    op.create_check_constraint('ck_diagnoses_result', "diagnoses", """schema_version IS NULL OR (
(status = 'succeeded' AND health IS NOT NULL AND health IN ('healthy','unhealthy','unknown')
AND outcome IS NOT NULL AND outcome IN ('healthy','diagnosed','inconclusive')
AND summary IS NOT NULL AND length(btrim(summary)) > 0 AND error_code IS NULL
AND ((health = 'healthy' AND outcome = 'healthy') OR (health != 'healthy' AND outcome != 'healthy'))
AND ((outcome = 'diagnosed' AND cause IS NOT NULL AND length(btrim(cause)) > 0 AND jsonb_array_length(cause_evidence_ids) > 0)
OR (outcome IN ('healthy','inconclusive') AND cause IS NULL AND cause_evidence_ids = '[]'::jsonb)))
OR (status != 'succeeded' AND health IS NULL AND outcome IS NULL AND summary IS NULL AND cause IS NULL
AND cause_evidence_ids = '[]'::jsonb
AND ((status IN ('pending','running') AND error_code IS NULL)
OR (status = 'failed' AND error_code IS NOT NULL AND error_code IN ('execution_failed','timeout'))
OR (status = 'cancelled' AND error_code IS NOT NULL AND error_code = 'cancelled'))))""")
    op.create_index("uq_diagnoses_structured_job", "diagnoses", ["job_id"], unique=True, postgresql_where=sa.text("schema_version IS NOT NULL"))
    op.create_index("ix_diagnoses_deployment_created", "diagnoses", ["deployment_id", "created_at", "id"], postgresql_where=sa.text("schema_version IS NOT NULL"))
    op.add_column("diagnosis_evidence", sa.Column("evidence_key", sa.String(128), nullable=True))
    op.add_column("diagnosis_evidence", sa.Column("position", sa.Integer(), nullable=True))
    op.add_column("diagnosis_evidence", sa.Column("payload", postgresql.JSONB(), nullable=True))
    op.create_unique_constraint("uq_diagnosis_evidence_key", "diagnosis_evidence", ["diagnosis_id", "evidence_key"])
    op.create_unique_constraint("uq_diagnosis_evidence_position", "diagnosis_evidence", ["diagnosis_id", "position"])
    op.create_check_constraint("ck_diagnosis_evidence_payload", "diagnosis_evidence", """(payload IS NULL AND evidence_key IS NULL AND position IS NULL)
OR (payload IS NOT NULL AND jsonb_typeof(payload) = 'object' AND payload ? 'id' AND payload ? 'tool'
AND jsonb_typeof(payload -> 'id') = 'string' AND jsonb_typeof(payload -> 'tool') = 'string'
AND evidence_key IS NOT NULL AND length(btrim(evidence_key)) > 0 AND position IS NOT NULL AND position BETWEEN 0 AND 12
AND payload ->> 'id' = evidence_key AND payload ->> 'tool' = tool AND command IS NULL AND output IS NULL
AND tool IN ('deployment_result','get_checks','read_logs','ue_connectivity','ping','iperf'))""")


def downgrade():
    # Downgrade would discard structured results. Require explicit archival/removal first.
    op.execute("DO $$ BEGIN IF EXISTS (SELECT 1 FROM diagnoses WHERE schema_version IS NOT NULL) OR EXISTS (SELECT 1 FROM diagnosis_evidence WHERE payload IS NOT NULL) THEN RAISE EXCEPTION 'Archive structured diagnoses before downgrade'; END IF; END $$")
    op.drop_constraint("ck_diagnosis_evidence_payload", "diagnosis_evidence", type_="check")
    op.drop_constraint("uq_diagnosis_evidence_position", "diagnosis_evidence", type_="unique")
    op.drop_constraint("uq_diagnosis_evidence_key", "diagnosis_evidence", type_="unique")
    for name in ("payload", "position", "evidence_key"):
        op.drop_column("diagnosis_evidence", name)
    op.drop_index("ix_diagnoses_deployment_created", table_name="diagnoses")
    op.drop_index("uq_diagnoses_structured_job", table_name="diagnoses")
    for name in ("ck_diagnoses_result", "ck_diagnoses_lifecycle", "ck_diagnoses_context"):
        op.drop_constraint(name, "diagnoses", type_="check")
    for name in ("fk_diagnoses_deployment_revision", "fk_diagnoses_spec_revision", "fk_diagnoses_deployment_id"):
        op.drop_constraint(name, "diagnoses", type_="foreignkey")
    op.drop_column("diagnoses", 'finished_at')
    op.drop_column("diagnoses", 'started_at')
    op.drop_column("diagnoses", 'error_code')
    op.drop_column("diagnoses", 'cause_evidence_ids')
    op.drop_column("diagnoses", 'summary')
    op.drop_column("diagnoses", 'outcome')
    op.drop_column("diagnoses", 'health')
    op.drop_column("diagnoses", 'request_snapshot')
    op.drop_column("diagnoses", 'include_peer_checks')
    op.drop_column("diagnoses", 'purpose')
    op.drop_column("diagnoses", 'status')
    op.drop_column("diagnoses", 'spec_version')
    op.drop_column("diagnoses", 'spec_id')
    op.drop_column("diagnoses", 'deployment_id')
    op.drop_column("diagnoses", 'schema_version')
    op.drop_constraint("uq_deployments_diagnosis_context", "deployments", type_="unique")
