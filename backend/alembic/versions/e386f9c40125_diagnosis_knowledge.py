"""Persist documentary references separately from live evidence."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
revision='e386f9c40125'
down_revision='d29b1037a640'
branch_labels=None
depends_on=None


def upgrade():
    op.add_column('diagnoses',sa.Column('knowledge',JSONB(),nullable=True))


def downgrade():
    op.execute("DO $$ BEGIN IF EXISTS (SELECT 1 FROM diagnoses WHERE knowledge IS NOT NULL AND knowledge != 'null'::jsonb) THEN RAISE EXCEPTION 'Archive knowledge references before downgrade'; END IF; END $$")
    op.drop_column('diagnoses','knowledge')
