"""Index restaurant coordinates for local demand queries."""
from alembic import op

revision = "0006_coordinates"
down_revision = "0005_surge_context"
branch_labels = None
depends_on = None


def upgrade():
    op.create_index("ix_restaurants_coordinates", "restaurants", ["lat", "lng"])


def downgrade():
    op.drop_index("ix_restaurants_coordinates", "restaurants")
