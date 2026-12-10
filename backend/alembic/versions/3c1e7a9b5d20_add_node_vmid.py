"""Store each node's Proxmox VM id, so a stop can delete the VM."""
from alembic import op
import sqlalchemy as sa

revision = "3c1e7a9b5d20"
down_revision = "8d02f41a7c10"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("nodes", sa.Column("vmid", sa.Integer(), nullable=True))


def downgrade():
    op.drop_column("nodes", "vmid")
