# Tomato Live

An order dispatch and live tracking backend built for the [problem statement](ps.md): a single-city food delivery system targeting 50,000 daily orders, asynchronous rider assignment, safe concurrent acceptance, live tracking, payments, and grounded AI support.

The implementation uses FastAPI, PostgreSQL, Redis GEO, and Redis Streams. The normal deployment runs API, outbox, and dispatch as separate services. The optional `INLINE_WORKERS` mode starts the same outbox and dispatch loops in the API container for hosts that only offer free web services.

Read [ARCHITECTURE.md](ARCHITECTURE.md) for the component design, transaction boundaries, failure handling, and scaling roadmap. The [evaluation report](docs/evaluation-readiness.md) records the checks performed against the brief.

## What is implemented

| Brief requirement | Status | Implementation |
| --- | --- | --- |
| M1 — Authentication and API design | Implemented | Signed JWTs, customer/restaurant/rider/admin roles, resource ownership checks, Pydantic validation, common error responses, OpenAPI at `/docs` |
| M2 — Order lifecycle and idempotency | Implemented | Explicit state transitions, payment gate, cancellation rules, customer-scoped idempotency keys, transactional creation |
| M3 — Rider locations | Implemented | Redis GEO, atomic location/freshness updates, nearest-rider queries, exclusion after 60 seconds without a ping |
| M4 — Async dispatch | Implemented | Transactional outbox, Redis Streams consumer group, 30-second offers, expiry/reassignment, row locks and uniqueness constraints |
| M5 — Tracking and ETA | Implemented | Authorized SSE, status/location updates, heartbeats, terminal event closure, ETA along the remaining delivery stops |
| M6 — Payments | Implemented | HMAC-SHA256 over the raw body, timestamp tolerance, amount validation, unique provider event IDs, replay rejection |
| M7 — AI support | Implemented | Authorized order lookup through a model tool call, factual answer rendering, operational delay classification |
| G1 — Race tests | Implemented | Concurrent order creation, repeated acceptance, capacity races, and illegal-transition coverage |
| G2 — Simulator | Implemented | Defaults to 200 orders and 100 moving riders; configurable to the evaluator's 300-order workload |

### Implemented bonuses

| Bonus | Behavior | How to inspect it |
| --- | --- | --- |
| Two-order batching | Same restaurant pickup, both drop-off permutations evaluated, per-customer added-time limits, persisted delivery sequence | Rider route API and `/api/riders/route-viewer` |
| Surge-aware assignment | Restaurant-local demand and fresh capacity determine bounded radius expansion; each offer records the pressure snapshot | Admin pressure and dispatch-history APIs |
| Rate limiting | Shared Redis counters with atomic expiry, hashed identity keys, `429` and `Retry-After` | Integration test and configurable request window |

Batching is opt-in with `BATCHING_ENABLED=true`. Surge is enabled by default. The evaluation Compose profile enables batching and raises the rate limit for the synthetic workload.

## Run locally

Docker Compose runs migrations before starting the API and workers.

```sh
# Preserve an existing .env, including provider credentials.
if [ ! -f .env ]; then cp .env.example .env; fi

docker compose up --build -d
```

- API documentation — [localhost:8000/docs](http://localhost:8000/docs)
- Readiness — [localhost:8000/health/ready](http://localhost:8000/health/ready)
- Rider route viewer — [localhost:8000/api/riders/route-viewer](http://localhost:8000/api/riders/route-viewer)

The ordinary local stack disables evaluation actor creation. To exercise the judge-facing flow, use the isolated evaluation stack below.

### Evaluation stack

This project has separate PostgreSQL and Redis instances and serves the API on port 18000. It enables the required actor hook and test webhook secret.

```sh
docker compose -p tomato-eval \
  -f compose.yaml -f compose.evaluation.yaml \
  up --build -d --wait --wait-timeout 120
```

Use a recent Docker Compose release supporting the `!override` and `!reset` tags used by the evaluation overlay.

Install Python 3.11+ development dependencies to run the HTTP scripts on the host:

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -e '.[dev]'

BASE_URL=http://localhost:18000 python scripts/evaluate.py
BASE_URL=http://localhost:18000 SIM_LAT=30 SIM_ORDERS=300 SIM_RIDERS=100 \
  python scripts/simulate.py
```

The acceptance runner waits for real offer and offline timeouts. It creates test data in a fresh geographic area on each run.

For every documented operation, including admin endpoints and live AI support, run the checker inside the evaluation container:

```sh
docker compose -p tomato-eval \
  -f compose.yaml -f compose.evaluation.yaml \
  run --rm --no-deps \
  -v "$PWD/scripts:/checks:ro" \
  -e BASE_URL=http://api:8000 \
  -e EVAL_LIVE_AI=true \
  -e EVAL_PROVISION_ADMIN=true \
  api python /checks/evaluate.py
```

The admin flag provisions a disposable identity using the evaluation database. The endpoint checks themselves use HTTP. Live AI calls use the configured provider and its quota.

### AI configuration

Put credentials in the ignored `.env` file using named variables:

```dotenv
OPENROUTER_API_KEY=<your-key>
SUPPORT_MODEL=openrouter/free
```

Alternatively use `OPENAI_API_KEY` with a compatible `SUPPORT_MODEL`. If both provider keys are present, OpenRouter takes precedence. Its base URL defaults to `https://openrouter.ai/api/v1`.

The live verification used OpenRouter's free router. Free-model availability, latency, and limits are external dependencies. The default model in `.env.example` is `gpt-4o-mini`; select an available model for your account. [OpenRouter documents the compatible tool-calling interface](https://openrouter.ai/docs/guides/features/tool-calling).

## Engineering walkthrough

### 1. Establish ownership before matching riders

The brief leaves the order body and restaurant association open. This implementation makes each order belong to one restaurant. Customers choose restaurant-owned menu items, the server calculates the total, and order items retain name and price snapshots.

Restaurants accept and prepare their own orders. Matching begins when that restaurant marks an order `READY`. Restaurant selection therefore follows the customer's menu choice.

```mermaid
stateDiagram-v2
    [*] --> PLACED
    PLACED --> ACCEPTED: Restaurant accepts after payment
    ACCEPTED --> READY: Restaurant marks ready
    READY --> PICKED_UP: Assigned rider picks up
    PICKED_UP --> DELIVERED: Assigned rider completes delivery
    PLACED --> CANCELLED
    ACCEPTED --> CANCELLED
    READY --> CANCELLED
    DELIVERED --> [*]
    CANCELLED --> [*]
```

Customers can cancel their own `PLACED` orders. The owning restaurant or an admin can cancel before pickup. Cancellation invalidates pending offers and releases an active assignment. Refund processing is outside the current implementation.

### 2. Commit readiness and the dispatch event together

A status request writes `READY` and an `order.ready` outbox row in one PostgreSQL transaction. A publisher forwards committed rows to Redis Streams. The dispatch worker then discovers riders and creates offers.

This closes the failure window where the database commits an order but the process dies before submitting its dispatch job. Publication is at least once. Repeated messages are handled by checking durable order, offer, and assignment state.

### 3. Make acceptance the point where capacity is claimed

Riders can receive multiple offers. An offer becomes an assignment only inside a PostgreSQL transaction that locks the order, then the rider, and rechecks expiry, assignment state, capacity, and route compatibility.

A unique assignment per order protects against double assignment. Serializing acceptance on the rider row protects capacity across different orders. The schema supports this protocol; the application transaction enforces the cross-row capacity rule.

A load run exposed a different issue: repeatedly offering every order to the same nearest rider left other riders idle. Dispatch now limits pending offers per rider while continuing to allow multiple offers. Locked candidates can be skipped during concurrent offer creation.

### 4. Treat GPS freshness as part of availability

Location pings update Redis GEO and a last-seen sorted set with one Lua script. Queries filter out riders silent for 60 seconds.

An early fallback idea was to use the last completed delivery address after Redis failure. That address can be old, so the implemented policy waits for fresh GPS. Redis holds live coordinates; PostgreSQL holds durable business state.

### 5. Turn batching into an explicit route

Batching started with restaurant equality and destination proximity. It now evaluates both delivery orders, checks each customer's added travel time, saves the accepted stop sequence, and uses it in ETA calculation.

Both orders must be picked up before delivery starts, and delivery must follow the stored sequence. The route endpoint exposes coordinates, separate versus combined distance, estimated savings, and added minutes. The viewer renders a waypoint diagram.

Distances use straight-line geometry and a configurable constant speed. The comparison covers restaurant-to-customer travel and excludes return journeys or deadheading.

### 6. Measure shortages locally

The first surge rule doubled the radius when the city-wide `READY` backlog exceeded 100. That could let demand in one area affect an unrelated neighborhood.

The implemented rule measures ready orders awaiting offers near the pickup restaurant, available slots on fresh riders, and capacity tentatively covered by live offers. A shortage expands the search within configured bounds. Candidate ordering remains nearest first, and acceptance still revalidates capacity and route feasibility.

### 7. Keep support answers tied to verified facts

The AI model requests an authorized order lookup tool. The backend renders status, assignment, and ETA from the tool result. This replaced trust in generated final prose, allowing the answer to stay grounded even when the question asks for an invented status.

Admins also receive heuristic delay classifications based on order state and age. Those labels identify possible operational delays; they do not establish a verified cause.

## Decisions and influences

| Decision | Reason and influence |
| --- | --- |
| Modular monolith with separate processes | The brief permits one deployable. Shared domain code keeps transactions understandable while API and worker processes can scale separately. |
| PostgreSQL for business state | Relational ownership, durable records, row locks, and uniqueness constraints make the acceptance guarantees explicit. |
| Redis GEO and Streams | GPS updates and nearby lookups need a small, frequently updated working set. Streams provide acknowledged background work and recovery. |
| Lua for Redis operations | Location/freshness updates and rate-limit expiry must be atomic. Final assignment is protected by the database transaction. |
| SSE with periodic reads | Customers mainly receive updates. Each stream sends current state and polls every two seconds, making reconnect behavior straightforward. |
| Separate offers and assignments | [Uber's fulfillment platform article](https://www.uber.com/us/en/blog/fulfillment-platform-rearchitecture/) informed the separation of delivery work, supply, and lifecycle state. |
| Local pressure and bounded search | [Uber H3](https://www.uber.com/se/en/blog/h3/) and [Swiggy's assignment zones](https://medium.com/swiggy-bytes/logistic-zones-for-assignment-48d9ce06c4a8) motivated geographic locality. The current implementation uses restaurant-centered radii. |
| Customer delay limits in batching | [Swiggy's delivery challenge](https://medium.com/swiggy-bytes/the-swiggy-delivery-challenge-part-two-f095930816e3) explains why delivery efficiency must be weighed against customer promises. |

These public articles influenced the model and tradeoffs. They do not describe this project's exact storage or matching implementation.

Other corrections made during verification included atomic rate-counter expiry, hashing bearer identities before using them as Redis keys, including the delivery leg in pickup-stage ETA, and returning `409` for previously processed payment events.

## API contract

All protected operations use `Authorization: Bearer <token>`. See `/docs` for schemas.

| Method and path | Purpose |
| --- | --- |
| `POST /api/eval/actors` | Opt-in test actors with JWTs |
| `POST /api/orders` | Customer order creation with `Idempotency-Key` |
| `GET /api/orders/{id}` | Authorized order state |
| `POST /api/orders/{id}/status` | Validated lifecycle transition |
| `POST /api/payments/webhook` | Signed payment success event |
| `GET /api/restaurants/{id}/menu` | Read menu |
| `POST /api/restaurants/{id}/menu` | Owning restaurant adds a menu item |
| `POST /api/riders/{id}/location` | Owning rider submits GPS |
| `GET /api/riders/{id}/offers` | Current unexpired offers |
| `POST /api/riders/{id}/offers/{offerId}/accept` | Transactional acceptance |
| `GET /api/riders/{id}/route` | Owning rider's active route |
| `GET /api/orders/{id}/track` | Authorized SSE tracking |
| `POST /api/support/ask` | Customer/admin order support |
| `GET /api/ops/restaurants/{id}/pressure` | Admin local supply/demand snapshot |
| `GET /api/ops/orders/{id}/dispatch` | Admin recent offers and recorded pressure |
| `GET /health/live`, `GET /health/ready`, `GET /metrics` | Process, dependencies, request counters |

The evaluation hook returns restaurant/rider profile IDs and customer user IDs. JWT subjects always identify users. Create a restaurant menu before submitting an order.

### Judge test login

There is no username/password sign-in or public signup flow. With the evaluation
hook enabled, create disposable test actors and use the returned role JWTs:

```sh
BASE_URL=https://tomato-live-r2-anirudh-ar9g.onrender.com
curl -sS "$BASE_URL/api/eval/actors" \
  -H 'Content-Type: application/json' \
  -d '{"riders":1,"restaurants":1,"customers":1,"near":{"lat":12.97,"lng":77.59},"rider_capacity":2}'
```

The response contains `riders: [{id, token, capacity}]`,
`restaurants: [{id, token}]`, and `customers: [{id, token}]`. Use each token as
`Authorization: Bearer <token>` for that role. The evaluation deployment has
`EVAL_ENABLED=true`; production must leave it disabled. Do not use these
disposable actors for real customer data.

An order request has the following shape:

```json
{
  "restaurant_id": "<restaurant-profile-id>",
  "items": [{"menu_item_id": "<menu-item-id>", "quantity": 1}],
  "delivery_lat": 12.98,
  "delivery_lng": 77.60
}
```

Order responses include `id`, `status`, `total`, and `payment_status`. Reusing an idempotency key with a different request returns `409`.

Payment requests follow the brief exactly:

```json
{
  "id": "provider-event-id",
  "type": "payment.succeeded",
  "data": {"order_id": "<order-id>", "amount": 25.00}
}
```

Sign `<unix-seconds>.<raw-body>` with HMAC-SHA256 and send `X-Signature: t=<unix-seconds>,v1=<hex-digest>`. The evaluation secret is `whsec_aiopen_r2_test`. Replays return `409` without another payment effect.

For tracking, send the bearer header using an SSE-capable HTTP client or streaming fetch:

```sh
curl -N -H "Authorization: Bearer $CUSTOMER_TOKEN" \
  "http://localhost:18000/api/orders/$ORDER_ID/track"
```

Frames use `event: tracking` and JSON `data`. Unchanged state produces heartbeat comments. Delivered and cancelled orders produce a final snapshot and close the stream. Location and ETA can be null before assignment or when GPS is stale.

Support accepts `{"order_id":"<id>","question":"Where is my order?"}` and also handles “Why is it late?”.

## AI usage log

- Runtime provider: OpenRouter's OpenAI-compatible API; deployed model setting:
  `openrouter/free`.
- Customer support asks the model for the `get_order_state` tool call. The API
  checks order access, executes the lookup against current backend state, then
  builds the customer answer from verified status, payment, rider, and ETA
  fields. Model-written status or ETA text is not returned as fact.
- Provider errors return `503`; the API does not make up an answer. Admin delay
  labels are calculated by a backend heuristic from order age and state, not
  generated by the model.
- Development disclosure: OpenAI Codex was used to help design, implement,
  document, and verify this project. The committed test suite and HTTP checks
  were run against the resulting code.

## Verification

| Check | Recorded local result |
| --- | --- |
| Regression suite | 56 tests passed |
| Full live-provider acceptance run | 114 checks across all 18 documented API operations; no untested operations |
| Public Render acceptance run | 108 checks passed; the admin-only dispatch-history endpoint was covered locally |
| Additional JWT checks | Expired token and stored-role mismatch rejected |
| Simulator | 300 orders, 100 moving riders, all delivered in 11.87 seconds |
| Parallel dispatch run | 300 orders delivered in 13.10 seconds with two dispatch workers |
| Database checks | No duplicate order assignments or active capacity overruns found |
| Schema and lint | Alembic reports no drift; Ruff F checks pass |

These are recorded local Docker results. The simulator completes preparation, pickup, and delivery immediately, so the figures measure the synthetic backend workflow. They are not physical delivery times or evidence of sustained 50,000-order production traffic.

Run the regression suite against a dedicated migrated test database and isolated Redis database:

```sh
export DATABASE_URL=postgresql+asyncpg://tomato:tomato@localhost:5432/tomato_test
export TEST_DATABASE_URL="$DATABASE_URL"
export REDIS_URL=redis://localhost:6379/1
alembic upgrade head
pytest
alembic check
ruff check --select F src tests scripts
```

Create `tomato_test` first. Integration tests skip when `TEST_DATABASE_URL` is absent. CI runs the regression suite, schema check, lint, image build, HTTP acceptance runner, and 300-order simulator. Live provider calls are opt-in and require credentials.

## Deployment and current limits

### Free Render deployment

`render.yaml` defines a free Render web service, free Key Value, and free
Postgres. Set `OPENROUTER_API_KEY` when Render prompts for the secret. The web
service runs migrations, then starts the API with `INLINE_WORKERS=true`; both
worker loops start with the API process and stop when Render spins the service
down. This preserves the worker code paths, but background work pauses while
the free service sleeps and resumes on the next request after Render wakes it.
Free Postgres expires 30 days after creation, so this stack alone cannot
guarantee database availability through Jan 31 if created more than 30 days
before then. Use a non-expiring managed Postgres plan or another provider for
that requirement.

For an evaluator deployment, use `ENVIRONMENT=evaluation`, `EVAL_ENABLED=true`, the brief's webhook secret, a private JWT secret, explicit trusted hosts, and provider credentials. Ordinary production mode rejects the test actor hook and public test payment secret.

[Production operation](docs/production.md) covers the production Compose file, migration ordering, HTTPS, host validation, secrets, and worker scaling. Public HTTPS and proxy SSE behavior must be checked on the actual exposed URL.

Current limits include straight-line ETA, two orders from one restaurant per batch, polling work per tracking subscriber, process-local metrics, and heuristic delay labels based on time since placement. JWT provisioning is available through the operator CLI; public signup, token refresh, refunds, traffic routing, and automatic rider repositioning are future integrations.

The original assumptions appended to `ps.md` are preserved as design history. This README and [ARCHITECTURE.md](ARCHITECTURE.md) describe the implemented restaurant ownership and GPS freshness policy.
