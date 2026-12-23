# Tomato Live
refer `ps.md`
## Development

Run the complete local stack with `docker compose up --build`. The API is
available at http://localhost:8000/docs. The migration service runs Alembic
before the API starts.

To enable the test actor endpoint locally, run
`EVAL_ENABLED=true docker compose up --build`. Keep it disabled in production.
Set a strong, private `JWT_SECRET` outside local development.

The evaluation endpoint creates users and their associated rider or restaurant
profiles and issues signed JWTs. Rider and restaurant IDs in responses refer to
profile IDs, while customer IDs refer to user IDs. Protected endpoints can use
`current_user` and `require_role` from `core.auth` and must also check resource
ownership. Production login and token refresh are outside this stage.

Capacity limits are enforced during assignment transactions in the dispatch
stage. The schema permits multiple offers and assignments per rider, with one
pending offer and one assignment per order.

### Run without the API container

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e '.[dev]'
docker compose up -d --wait
cp .env.example .env
alembic upgrade head
uvicorn tomato_live.main:app --reload
```

Use `/health/live` for process liveness and `/health/ready` for PostgreSQL and
Redis connectivity. Run tests with `pytest`. Generate migrations with
`alembic revision -m "description"` and review them before applying.
The Compose credentials are for local development only.

### architectural decisions
- fastapi -> direct api support and native ai libraries 
- redis -> redis geo, redis queue
- lua scripts -> atomic and control over race conditions
- postgres -> rel. database. can later migrate to cockroachDB when scaling globally for better geo based partioning 
- python outbox worker 
