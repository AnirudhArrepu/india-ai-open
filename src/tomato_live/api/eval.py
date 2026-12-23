from typing import Annotated

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from tomato_live.core.auth import issue_token
from tomato_live.core.config import settings
from tomato_live.models.entities import Restaurant, Rider, User

router = APIRouter(prefix="/api/eval", tags=["evaluation"])


class Coordinates(BaseModel):
    lat: Annotated[float, Field(ge=-85.05112878, le=85.05112878)]
    lng: Annotated[float, Field(ge=-180, le=180)]


class ActorsRequest(BaseModel):
    riders: Annotated[int, Field(ge=0, le=2000)]
    restaurants: Annotated[int, Field(ge=0, le=2000)]
    customers: Annotated[int, Field(ge=0, le=2000)]
    near: Coordinates
    rider_capacity: Annotated[int, Field(ge=1, le=100)] = 2


@router.post("/actors")
async def create_actors(body: ActorsRequest, request: Request):
    if not settings.eval_enabled:
        raise HTTPException(status_code=404, detail="Not found")
    result = {"riders": [], "restaurants": [], "customers": []}
    async with request.app.state.resources.sessions.begin() as session:
        for role, count in (("rider", body.riders), ("restaurant", body.restaurants), ("customer", body.customers)):
            for _ in range(count):
                user = User(role=role)
                session.add(user)
                await session.flush()
                token = issue_token(user)
                if role == "rider":
                    actor = Rider(user_id=user.id, capacity=body.rider_capacity)
                elif role == "restaurant":
                    actor = Restaurant(user_id=user.id, name="Evaluation restaurant", lat=body.near.lat, lng=body.near.lng)
                else:
                    result["customers"].append({"id": str(user.id), "token": token})
                    continue
                session.add(actor)
                await session.flush()
                entry = {"id": str(actor.id), "token": token}
                if role == "rider":
                    entry["capacity"] = actor.capacity
                result[role + "s"].append(entry)
    return result
