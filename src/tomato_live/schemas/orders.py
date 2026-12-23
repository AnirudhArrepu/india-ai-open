from decimal import Decimal
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, Field, model_validator


class ItemInput(BaseModel):
    menu_item_id: UUID
    quantity: Annotated[int, Field(ge=1, le=100)]


class OrderInput(BaseModel):
    restaurant_id: UUID
    items: Annotated[list[ItemInput], Field(min_length=1, max_length=100)]
    delivery_lat: Annotated[float, Field(ge=-90, le=90)]
    delivery_lng: Annotated[float, Field(ge=-180, le=180)]

    @model_validator(mode="after")
    def unique_items(self):
        if len({item.menu_item_id for item in self.items}) != len(self.items):
            raise ValueError("Duplicate menu items")
        return self


class OrderOutput(BaseModel):
    id: UUID
    restaurant_id: UUID
    customer_id: UUID
    status: str
    total: Decimal
    payment_status: str


class PaymentData(BaseModel):
    order_id: UUID
    amount: Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2)]


class PaymentWebhook(BaseModel):
    id: Annotated[str, Field(min_length=1, max_length=200)]
    type: str
    data: PaymentData
