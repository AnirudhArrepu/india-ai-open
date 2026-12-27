# Verification results

Verified locally using the Python 3.12 Docker image, PostgreSQL 16, and Redis 7.
The suite now includes surge tests for local shortages, balanced supply,
pending offers, stale GPS, radius caps, farther-rider assignment, and isolation
from remote backlogs. Ruff's F checks and Alembic schema checks are also run.

The test suite covers concurrent order idempotency, webhook signatures and
duplicates, payment gating, two-order route planning, preserved stop ordering,
per-customer added-time limits, authenticated route viewing, ETA ordering,
delivery sequencing, terminal SSE events, mocked AI tool calls, concurrent
acceptance, capacity races, expired offers, and stale GPS exclusion.

The 300-order / 100-rider simulator completed all orders in 14.39 seconds in
the local Docker environment with batching enabled and the rate limit increased
for simulation. This is a synthetic run with immediate simulated preparation,
pickup, and delivery, rather than a real travel-time benchmark.

Post-run database queries found zero duplicate order assignments and zero
active capacity violations. The concurrent capacity test independently checks
that racing accepts for a capacity-one rider create only one assignment.
Alembic reports no schema drift after applying all migrations.

To reproduce, start PostgreSQL and Redis, migrate a dedicated test database,
install the development dependencies, then run:

```sh
TEST_DATABASE_URL=postgresql+asyncpg://user:password@localhost/test_db pytest
alembic check
ruff check --select F src tests scripts
```

Set DATABASE_URL to the same test database for Alembic. The integration suite
also requires REDIS_URL. Use an isolated Redis database for tests.

For the simulator, start the full stack with EVAL_ENABLED=true,
BATCHING_ENABLED=true, and RATE_LIMIT_REQUESTS=10000, then run:

```sh
SIM_ORDERS=300 SIM_RIDERS=100 python scripts/simulate.py
```

Real AI-provider calls were exercised through OpenRouter in the full HTTP
runner, including both required questions and protection against an injected
false status. The tool protocol is also covered by a mocked integration test. Public
deployment, traffic routing, and browser interaction with the route diagram
are outside these local verification results.
