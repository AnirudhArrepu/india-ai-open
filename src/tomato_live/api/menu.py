from decimal import Decimal
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from tomato_live.core.auth import require_role
from tomato_live.models.entities import MenuItem, Restaurant, User

router = APIRouter(prefix="/api/restaurants", tags=["menus"])


class MenuItemInput(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=200)]
    price: Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2)]


class MenuItemOutput(MenuItemInput):
    id: UUID

    model_config = {"from_attributes": True}


@router.get("/{restaurant_id}/menu", response_model=list[MenuItemOutput])
async def get_menu(restaurant_id: UUID, request: Request):
    async with request.app.state.resources.sessions() as session:
        if await session.get(Restaurant, restaurant_id) is None:
            raise HTTPException(404, "Restaurant not found")
        return (await session.scalars(select(MenuItem).where(MenuItem.restaurant_id == restaurant_id))).all()


@router.post("/{restaurant_id}/menu", response_model=MenuItemOutput, status_code=201)
async def add_menu_item(restaurant_id: UUID, body: MenuItemInput, request: Request,
                        user: User = Depends(require_role("restaurant"))):
    async with request.app.state.resources.sessions.begin() as session:
        restaurant = await session.scalar(select(Restaurant).where(Restaurant.id == restaurant_id, Restaurant.user_id == user.id))
        if restaurant is None:
            raise HTTPException(404, "Restaurant not found")
        item = MenuItem(restaurant_id=restaurant_id, name=body.name, price=body.price)
        session.add(item)
        await session.flush()
        return MenuItemOutput.model_validate(item)
