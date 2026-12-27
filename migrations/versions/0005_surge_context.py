"""Store pressure measurements used for rider offers."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0005_surge_context"
down_revision = "0004_route_position"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("rider_offers", sa.Column("dispatch_context", JSONB(), nullable=False,
                                          server_default=sa.text("'{}'::jsonb")))


def downgrade():
    op.drop_column("rider_offers", "dispatch_context")
