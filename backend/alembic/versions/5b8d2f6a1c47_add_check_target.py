"""Store what each runtime check looked at (an NF, an IMSI, IMSI/DNN)."""
from alembic import op
import sqlalchemy as sa

revision = "5b8d2f6a1c47"
down_revision = "3c1e7a9b5d20"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("deployment_checks", sa.Column("target", sa.String(), nullable=True))


def downgrade():
    op.drop_column("deployment_checks", "target")
