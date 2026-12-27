import os

import pytest
from fastapi import HTTPException

from test_dispatch_limits import seeded as seeded
from tomato_live.models.entities import Order, User
from tomato_live.services.transitions import NEXT, change_status

pytestmark = pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="requires PostgreSQL")

ILLEGAL = [(source, target) for source in NEXT
           for target in ("ACCEPTED", "READY", "PICKED_UP", "DELIVERED", "CANCELLED")
           if target not in NEXT[source]]


@pytest.mark.parametrize("source,target", ILLEGAL)
async def test_every_illegal_transition_is_rejected(seeded, source, target):
    resources, users, _, orders, _ = seeded
    async with resources.sessions.begin() as session:
        actor = await session.get(User, users[0].id)
        actor.role = "admin"
        order = await session.get(Order, orders[0].id)
        order.status = source
    with pytest.raises(HTTPException) as error:
        async with resources.sessions.begin() as session:
            actor = await session.get(User, users[0].id)
            await change_status(session, actor, orders[0].id, target)
    assert error.value.status_code == 409
    async with resources.sessions() as session:
        assert (await session.get(Order, orders[0].id)).status == source
