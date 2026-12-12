"""Store Diagnosis results and ordered evidence in one JSONB document.

No existing application writer uses the former placeholder tables. Refuse an
upgrade with existing data rather than silently deleting it. Deployments that
already applied an earlier version of this unpublished revision must coordinate
its replacement before upgrading; do not run it against shared databases.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = 'c1a8b7d29031'
down_revision = '5b8d2f6a1c47'
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""DO $$ BEGIN
        IF EXISTS (SELECT 1 FROM diagnoses) OR EXISTS (SELECT 1 FROM diagnosis_evidence) THEN
            RAISE EXCEPTION 'Archive existing diagnoses and evidence before upgrade';
        END IF;
    END $$""")
    op.drop_table('diagnosis_evidence')
    op.drop_column('diagnoses', 'cause')
    op.add_column('diagnoses', sa.Column('deployment_id', sa.UUID(), nullable=False))
    op.add_column('diagnoses', sa.Column('result', postgresql.JSONB(), nullable=False))
    op.create_foreign_key('fk_diagnoses_deployment', 'diagnoses', 'deployments', ['deployment_id'], ['id'])
    op.create_unique_constraint('uq_diagnoses_job', 'diagnoses', ['job_id'])


def downgrade():
    op.execute("""DO $$ BEGIN
        IF EXISTS (SELECT 1 FROM diagnoses) THEN
            RAISE EXCEPTION 'Archive structured diagnoses before downgrade';
        END IF;
    END $$""")
    op.drop_constraint('uq_diagnoses_job', 'diagnoses', type_='unique')
    op.drop_constraint('fk_diagnoses_deployment', 'diagnoses', type_='foreignkey')
    op.drop_column('diagnoses', 'result')
    op.drop_column('diagnoses', 'deployment_id')
    op.add_column('diagnoses', sa.Column('cause', sa.Text(), nullable=True))
    op.create_table('diagnosis_evidence',
        sa.Column('id', sa.UUID(), primary_key=True),
        sa.Column('diagnosis_id', sa.UUID(), sa.ForeignKey('diagnoses.id'), nullable=False),
        sa.Column('tool', sa.String(), nullable=False),
        sa.Column('command', sa.Text(), nullable=True),
        sa.Column('output', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False))
