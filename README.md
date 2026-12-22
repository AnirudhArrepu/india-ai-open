# Tomato Live
refer `ps.md`
## Development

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
