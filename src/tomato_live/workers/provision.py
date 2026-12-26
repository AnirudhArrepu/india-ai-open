"""Trusted operator command for provisioning a user and a short-lived JWT."""
import argparse
import asyncio
import json

from tomato_live.core.auth import issue_token
from tomato_live.core.config import settings
from tomato_live.core.resources import Resources
from tomato_live.models.entities import Restaurant, Rider, User


async def run(args):
    resources = Resources(settings)
    try:
        async with resources.sessions.begin() as session:
            user = User(role=args.role)
            session.add(user)
            await session.flush()
            profile = None
            if args.role == "restaurant":
                if args.lat is None or args.lng is None or not args.name:
                    raise ValueError("Restaurant requires --lat, --lng, and --name")
                if not (-85 <= args.lat <= 85 and -180 <= args.lng <= 180):
                    raise ValueError("Invalid restaurant coordinates")
                profile = Restaurant(user_id=user.id, name=args.name, lat=args.lat, lng=args.lng)
            if args.role == "rider":
                if args.capacity < 1:
                    raise ValueError("Capacity must be positive")
                profile = Rider(user_id=user.id, capacity=args.capacity)
            if profile:
                session.add(profile)
                await session.flush()
            result = {"user_id": str(user.id), "id": str(profile.id if profile else user.id),
                      "role": user.role, "token": issue_token(user)}
        print(json.dumps(result))
    finally:
        await resources.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("role", choices=["customer", "restaurant", "rider", "admin"])
    parser.add_argument("--name")
    parser.add_argument("--lat", type=float)
    parser.add_argument("--lng", type=float)
    parser.add_argument("--capacity", type=int, default=2)
    asyncio.run(run(parser.parse_args()))
