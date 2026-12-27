# Production operation

Build and push the Docker image to your registry, selecting an immutable tag.
Supply APP_IMAGE and create .env.production with ENVIRONMENT=production,
DATABASE_URL, REDIS_URL, JWT_SECRET, PAYMENT_WEBHOOK_SECRET, and TRUSTED_HOSTS
(a JSON list of permitted hostnames). Set HEALTHCHECK_HOST to one of those
hostnames so container probes pass host validation. JWT_SECRET must contain at least 32
characters. Use private credentials and keep EVAL_ENABLED=false.

Run with docker compose -f compose.production.yaml up -d. Migrations finish
before application processes start. Place the API behind an HTTPS reverse
proxy. Disable response buffering for SSE, permit streaming connections, and
use an idle timeout above the heartbeat interval. Keep /metrics on a private
network or restrict it at the proxy.

Use managed PostgreSQL with automated backups and point-in-time recovery.
Rehearse restoration on a separate database. Use a dedicated Redis deployment
with persistence, replication, and a noeviction memory policy. Monitor memory,
stream length, dead-letter events, unpublished outbox age, and order assignment
latency. Retain pending stream messages until acknowledged. Archive and trim
acknowledged messages after a retention window suitable for recovery.

The outbox publishes at least once. The dispatch handler checks durable order,
offer, and assignment state, making repeated deliveries safe. The database
sweep recovers READY orders after Redis loss. Fresh rider pings repopulate GPS.
Stale GPS is excluded from matching. No historical delivery address is treated
as a fresh GPS observation.

Enable BATCHING_ENABLED=true to permit up to two active orders with the same
restaurant and nearby destinations. BATCH_MAX_DETOUR_KM bounds destination
separation. This heuristic assumes straight-line distances and requires road
routing before promising exact delivery deadlines. Surge matching measures
restaurant-local demand and fresh supply, expands its radius under shortage,
and caps it at SURGE_MAX_RADIUS_KM. Configure SURGE_ENABLED,
SURGE_PRESSURE_THRESHOLD, and SURGE_EXPANSION_FACTOR for your service area.
Each offer records the measurements used for dispatch. Pending offers are
treated as tentative capacity claims for pressure estimation. Accepted
assignments remain protected by PostgreSQL locks.

Authentication currently issues tokens through the opt-in evaluation endpoint.
Production can use the trusted operator command
`python -m tomato_live.workers.provision customer` to create a user and token.
Use `rider --capacity 2` or
`restaurant --name Example --lat 12.97 --lng 77.59` for profiles.
Its output contains credentials and must be handled privately.
For public onboarding, integrate your identity provider or trusted internal provisioning
process to issue HS256 JWTs with sub, role, iss, iat, and exp claims for existing
users. Issuer defaults to tomato-live. There is no public signup or password
login flow. Integrate an identity provider before public onboarding.

AI support requires an API key and provider availability. The model requests
the authorized order lookup tool. Customer answers are rendered from its
verified result, preventing model prose from overriding status or ETA.
Refund processing, traffic-aware ETA, and geographic sharding remain separate
product and infrastructure integrations.

CI runs migrations and tests against PostgreSQL, then builds the image. A
passing CI run and a staging load run are release gates. This repository has
not yet been exercised against a production environment.

## Evaluation deployment

For free web-service hosts that cannot run a free background worker, set
`INLINE_WORKERS=true`. The API lifespan starts the existing outbox and dispatch
loops as managed asyncio tasks and cancels them cleanly on shutdown. Use this
only when the platform suspends the whole web service while idle: queue
processing pauses during suspension and resumes after the service wakes. The
standard Compose and paid Render configurations keep workers as separate
services.

Render's free Blueprint is in `render.yaml`. Its free Postgres database expires
30 days after creation, and its free web service can sleep after 15 minutes
without inbound traffic. A free deployment therefore does not provide an
always-on worker or guarantee database availability beyond that 30-day window.

The official evaluator requires the actor hook and the published test webhook
secret. Set ENVIRONMENT=evaluation, EVAL_ENABLED=true, and
PAYMENT_WEBHOOK_SECRET=whsec_aiopen_r2_test on an isolated evaluation deployment.
Use a private JWT_SECRET of at least 32 characters and explicit TRUSTED_HOSTS.
Production mode continues to prohibit these test settings. Provide OPENROUTER_API_KEY
or OPENAI_API_KEY and a matching SUPPORT_MODEL to exercise live AI support.
The evaluation endpoint deliberately creates test
identities without authentication, so do not connect this deployment to customer data.

The local evaluation stack uses its own project, database, Redis, and port:

```sh
docker compose -p tomato-eval -f compose.yaml -f compose.evaluation.yaml up --build -d
BASE_URL=http://localhost:18000 python scripts/evaluate.py
BASE_URL=http://localhost:18000 SIM_LAT=30 SIM_ORDERS=300 python scripts/simulate.py
```
