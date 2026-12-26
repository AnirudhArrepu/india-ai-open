# Production operation

Build and push the Docker image to your registry, selecting an immutable tag.
Supply APP_IMAGE and create .env.production with ENVIRONMENT=production,
DATABASE_URL, REDIS_URL, JWT_SECRET, PAYMENT_WEBHOOK_SECRET, and TRUSTED_HOSTS
(a JSON list of permitted hostnames). JWT_SECRET must contain at least 32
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
routing before promising exact delivery deadlines. Dispatch doubles its
search radius when READY backlog exceeds 100.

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

AI support requires an API key and provider availability. Responses use order
tool data, but model-generated prose still needs evaluation for grounding.
Refund processing, traffic-aware ETA, and geographic sharding remain separate
product and infrastructure integrations.

CI runs migrations and tests against PostgreSQL, then builds the image. A
passing CI run and a staging load run are release gates. This repository has
not yet been exercised against a production environment.
