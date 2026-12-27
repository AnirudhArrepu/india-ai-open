from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean, CheckConstraint, DateTime, Float, ForeignKey, Index, Integer,
    Numeric, String, UniqueConstraint, Uuid, func, text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Entity:
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class User(Entity, Base):
    __tablename__ = "users"
    __table_args__ = (CheckConstraint("role IN ('customer','restaurant','rider','admin')", name="ck_users_role"),)
    role: Mapped[str] = mapped_column(String(20))


class Restaurant(Entity, Base):
    __tablename__ = "restaurants"
    __table_args__ = (Index("ix_restaurants_coordinates", "lat", "lng"),)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    lat: Mapped[float] = mapped_column(Float)
    lng: Mapped[float] = mapped_column(Float)


class MenuItem(Entity, Base):
    __tablename__ = "menu_items"
    __table_args__ = (CheckConstraint("price >= 0", name="ck_menu_price"),)
    restaurant_id: Mapped[UUID] = mapped_column(ForeignKey("restaurants.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    price: Mapped[Decimal] = mapped_column(Numeric(12, 2))


class Rider(Entity, Base):
    __tablename__ = "riders"
    __table_args__ = (CheckConstraint("capacity > 0", name="ck_rider_capacity"),)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), unique=True)
    capacity: Mapped[int] = mapped_column(Integer, default=2)


class Order(Entity, Base):
    __tablename__ = "orders"
    __table_args__ = (
        Index("ix_orders_status_created", "status", "created_at"),
        CheckConstraint("status IN ('PLACED','ACCEPTED','READY','PICKED_UP','DELIVERED','CANCELLED')", name="ck_order_status"),
        CheckConstraint("total >= 0", name="ck_order_total"),
    )
    customer_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    restaurant_id: Mapped[UUID] = mapped_column(ForeignKey("restaurants.id"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="PLACED")
    total: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    delivery_lat: Mapped[float] = mapped_column(Float)
    delivery_lng: Mapped[float] = mapped_column(Float)


class OrderItem(Entity, Base):
    __tablename__ = "order_items"
    __table_args__ = (CheckConstraint("quantity > 0 AND unit_price >= 0", name="ck_order_item_values"),)
    order_id: Mapped[UUID] = mapped_column(ForeignKey("orders.id"), index=True)
    menu_item_id: Mapped[UUID] = mapped_column(ForeignKey("menu_items.id"))
    name_snapshot: Mapped[str] = mapped_column(String(200))
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    quantity: Mapped[int] = mapped_column(Integer)


class Payment(Entity, Base):
    __tablename__ = "payments"
    __table_args__ = (
        CheckConstraint("amount >= 0", name="ck_payment_amount"),
        CheckConstraint("status IN ('PENDING','SUCCEEDED')", name="ck_payment_status"),
    )
    order_id: Mapped[UUID] = mapped_column(ForeignKey("orders.id"), unique=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    status: Mapped[str] = mapped_column(String(20), default="PENDING")


class PaymentEvent(Entity, Base):
    __tablename__ = "payment_events"
    provider_event_id: Mapped[str] = mapped_column(String(200), unique=True)
    payment_id: Mapped[UUID] = mapped_column(ForeignKey("payments.id"))


class RiderOffer(Entity, Base):
    __tablename__ = "rider_offers"
    __table_args__ = (
        Index("uq_pending_offer_order", "order_id", unique=True, postgresql_where=text("status = 'PENDING'")),
        Index("ix_offers_status_expiry", "status", "expires_at"),
        CheckConstraint("status IN ('PENDING','ACCEPTED','EXPIRED','CANCELLED')", name="ck_offer_status"),
    )
    order_id: Mapped[UUID] = mapped_column(ForeignKey("orders.id"), index=True)
    rider_id: Mapped[UUID] = mapped_column(ForeignKey("riders.id"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="PENDING")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    dispatch_context: Mapped[dict] = mapped_column(JSONB, default=dict, server_default=text("'{}'::jsonb"))


class OrderAssignment(Entity, Base):
    __tablename__ = "order_assignments"
    __table_args__ = (Index("ix_assignment_rider_active", "rider_id", "active"),)
    order_id: Mapped[UUID] = mapped_column(ForeignKey("orders.id"), unique=True)
    rider_id: Mapped[UUID] = mapped_column(ForeignKey("riders.id"), index=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    route_position: Mapped[int] = mapped_column(Integer, default=1, server_default="1")


class IdempotencyKey(Entity, Base):
    __tablename__ = "idempotency_keys"
    __table_args__ = (UniqueConstraint("user_id", "key", name="uq_idempotency_user_key"),)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    key: Mapped[str] = mapped_column(String(200))
    request_hash: Mapped[str] = mapped_column(String(64))
    order_id: Mapped[UUID] = mapped_column(ForeignKey("orders.id"))


class OutboxEvent(Entity, Base):
    __tablename__ = "outbox_events"
    event_type: Mapped[str] = mapped_column(String(100))
    payload: Mapped[dict] = mapped_column(JSONB)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
