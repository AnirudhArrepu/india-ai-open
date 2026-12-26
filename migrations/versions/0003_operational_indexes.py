"""Indexes for dispatch recovery and database validation."""
from alembic import op

revision = "0003_operational"
down_revision = "0002_domain"
branch_labels = None
depends_on = None


def upgrade():
    op.create_index("ix_orders_status_created", "orders", ["status", "created_at"])
    op.create_index("ix_offers_status_expiry", "rider_offers", ["status", "expires_at"])
    op.create_index("ix_assignment_rider_active", "order_assignments", ["rider_id", "active"])
    op.create_check_constraint("ck_payment_amount", "payments", "amount >= 0")
    op.create_check_constraint("ck_payment_status", "payments", "status IN ('PENDING','SUCCEEDED')")
    op.create_check_constraint("ck_offer_status", "rider_offers", "status IN ('PENDING','ACCEPTED','EXPIRED','CANCELLED')")


def downgrade():
    op.drop_constraint("ck_offer_status", "rider_offers", type_="check")
    op.drop_constraint("ck_payment_status", "payments", type_="check")
    op.drop_constraint("ck_payment_amount", "payments", type_="check")
    op.drop_index("ix_assignment_rider_active", "order_assignments")
    op.drop_index("ix_offers_status_expiry", "rider_offers")
    op.drop_index("ix_orders_status_created", "orders")
