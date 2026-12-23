"""Create identity, order and dispatch tables."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

revision = "0002_domain"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None


def col(name, type_, **kwargs):
    return sa.Column(name, type_, nullable=False, **kwargs)


def fk(name, target, **kwargs):
    return sa.Column(name, sa.Uuid(), sa.ForeignKey(target), nullable=False, **kwargs)


def table(name, *columns):
    op.create_table(name,
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        *columns)


def upgrade():
    table("users", col("role", sa.String(20)),
          sa.CheckConstraint("role IN ('customer','restaurant','rider','admin')", name="ck_users_role"))
    table("restaurants", fk("user_id", "users.id", unique=True), col("name", sa.String(200)),
          col("lat", sa.Float()), col("lng", sa.Float()))
    table("menu_items", fk("restaurant_id", "restaurants.id"), col("name", sa.String(200)),
          col("price", sa.Numeric(12, 2)), sa.CheckConstraint("price >= 0", name="ck_menu_price"))
    table("riders", fk("user_id", "users.id", unique=True), col("capacity", sa.Integer()),
          sa.CheckConstraint("capacity > 0", name="ck_rider_capacity"))
    table("orders", fk("customer_id", "users.id"), fk("restaurant_id", "restaurants.id"),
          col("status", sa.String(20)), col("total", sa.Numeric(12, 2)),
          col("delivery_lat", sa.Float()), col("delivery_lng", sa.Float()),
          sa.CheckConstraint("status IN ('PLACED','ACCEPTED','READY','PICKED_UP','DELIVERED','CANCELLED')", name="ck_order_status"),
          sa.CheckConstraint("total >= 0", name="ck_order_total"))
    table("order_items", fk("order_id", "orders.id"), fk("menu_item_id", "menu_items.id"),
          col("name_snapshot", sa.String(200)), col("unit_price", sa.Numeric(12, 2)),
          col("quantity", sa.Integer()), sa.CheckConstraint("quantity > 0 AND unit_price >= 0", name="ck_order_item_values"))
    table("payments", fk("order_id", "orders.id", unique=True), col("amount", sa.Numeric(12, 2)), col("status", sa.String(20)))
    table("payment_events", col("provider_event_id", sa.String(200), unique=True), fk("payment_id", "payments.id"))
    table("rider_offers", fk("order_id", "orders.id"), fk("rider_id", "riders.id"),
          col("status", sa.String(20)), col("expires_at", sa.DateTime(timezone=True)))
    op.create_index("uq_pending_offer_order", "rider_offers", ["order_id"], unique=True, postgresql_where=sa.text("status = 'PENDING'"))
    table("order_assignments", fk("order_id", "orders.id", unique=True), fk("rider_id", "riders.id"), col("active", sa.Boolean()))
    table("idempotency_keys", fk("user_id", "users.id"), col("key", sa.String(200)),
          col("request_hash", sa.String(64)), fk("order_id", "orders.id"),
          sa.UniqueConstraint("user_id", "key", name="uq_idempotency_user_key"))
    table("outbox_events", col("event_type", sa.String(100)), col("payload", pg.JSONB()),
          sa.Column("published_at", sa.DateTime(timezone=True), nullable=True))
    for name, columns in {
        "menu_items": ["restaurant_id"], "orders": ["customer_id", "restaurant_id"],
        "order_items": ["order_id"], "rider_offers": ["order_id", "rider_id"],
        "order_assignments": ["rider_id"], "outbox_events": ["published_at"],
    }.items():
        for column in columns:
            op.create_index(f"ix_{name}_{column}", name, [column])


def downgrade():
    for name in ("outbox_events", "idempotency_keys", "order_assignments", "rider_offers",
                 "payment_events", "payments", "order_items", "orders", "riders",
                 "menu_items", "restaurants", "users"):
        op.drop_table(name)
