"""Persist delivery order for batched assignments."""
from alembic import op
import sqlalchemy as sa

revision = "0004_route_position"
down_revision = "0003_operational"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("order_assignments", sa.Column("route_position", sa.Integer(), nullable=False, server_default="1"))


def downgrade():
    op.drop_column("order_assignments", "route_position")
