"""Scope existing plugin metadata by owning agent."""
from alembic import op
import sqlalchemy as sa

revision = "f719c6a08321"
down_revision = "8d02f41a7c10"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("plugins", sa.Column("agent", sa.String(), nullable=False, server_default="planner"))
    op.execute("UPDATE plugins SET agent = 'diagnosis' WHERE plugin_id IN ('checks', 'logs')")


def downgrade():
    op.drop_column("plugins", "agent")
