"""Persist trusted execution inputs on jobs; reuse deployment nodes for inventory."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
revision = 'd29b1037a640'
down_revision = ('c1a8b7d29031', '5b8d2f6a1c47')
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('jobs', sa.Column('input', JSONB(), nullable=False, server_default='{}'))


def downgrade():
    op.execute("DO $$ BEGIN IF EXISTS (SELECT 1 FROM jobs WHERE input != '{}'::jsonb) THEN RAISE EXCEPTION 'Archive job inputs before downgrade'; END IF; END $$")
    op.drop_column('jobs', 'input')
