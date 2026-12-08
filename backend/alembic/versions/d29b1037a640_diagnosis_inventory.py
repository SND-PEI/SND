"""Trusted provisioner inventory for queued diagnoses."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
revision='d29b1037a640'
down_revision='c1a8b7d29031'
branch_labels=None
depends_on=None


def upgrade():
    op.add_column('deployments',sa.Column('diagnosis_inventory',JSONB(),nullable=True))


def downgrade():
    op.drop_column('deployments','diagnosis_inventory')
