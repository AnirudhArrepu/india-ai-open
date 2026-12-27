# Tomato Live

See [evaluation readiness](docs/evaluation-readiness.md) for checks against
`ps.md`, measured results, and settings required for evaluator access.

Surge-aware assignment measures demand within `DISPATCH_RADIUS_KM` of each
restaurant. It counts ready orders awaiting an offer and available slots on
fresh riders, subtracting slots tentatively covered by live offers. A demand
ratio of at least `SURGE_PRESSURE_THRESHOLD` (or no remaining supply) expands
the search by `SURGE_EXPANSION_FACTOR`, capped by `SURGE_MAX_RADIUS_KM`.
Nearest eligible riders are still considered first. Set `SURGE_ENABLED=false`
to retain the base radius. Capacity and route compatibility are checked again
at acceptance.

Admins can inspect `GET /api/ops/restaurants/{id}/pressure` for live local
measurements and `GET /api/ops/orders/{id}/dispatch` for the last 50 offers
and their recorded pressure context. These endpoints require an admin JWT.
Measurements are advisory snapshots and can change during concurrent dispatch.
The policy expands matching coverage without changing customer prices.

Batching can be enabled with `BATCHING_ENABLED=true`. Up to two orders share
a restaurant pickup. The planner evaluates both delivery sequences and rejects
batches exceeding `BATCH_MAX_ADDED_MINUTES` for either customer. The rider's
`GET /api/riders/{id}/route` returns ordered coordinates for map rendering,
separate versus combined distance, savings, and added delivery time.
Delivery sequence is saved at acceptance and enforced when marking delivery.
Customer tracking includes delivery position and ETA along the remaining stops.
Distances use straight-line geometry and configurable constant speed, so the
returned polyline represents waypoint connections, not road directions.
Open `/api/riders/route-viewer` to view the route diagram and savings using
your rider ID and bearer token. No credentials are stored in browser storage.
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

### Orders and payments

Customers can create an order using `POST /api/orders` with a bearer token and
`Idempotency-Key` header. The request contains `restaurant_id`, `items`
(`menu_item_id` and `quantity`), `delivery_lat`, and `delivery_lng`.
Prices are calculated from the restaurant's menu. Reusing a key with a
different request returns 409.

`GET /api/orders/{id}` is available to the owner, the restaurant, an assigned
rider, or an admin. Payment starts as `PENDING`. The mock provider posts
`{"id":"evt_1","type":"payment.succeeded","data":{"order_id":"...","amount":123.45}}`
to `/api/payments/webhook` with `X-Signature: t=<unix seconds>,v1=<hex>`.
Sign the exact raw request bytes prefixed with the timestamp and a period using
HMAC-SHA256 and `PAYMENT_WEBHOOK_SECRET`. The default is the brief's test secret;
configure a private secret for production. Successful payment updates payment
state. Restaurant acceptance requires successful payment.
Previously processed webhook event IDs return 409 with no additional effect.

### Order lifecycle and dispatch queue

`POST /api/orders/{id}/status` accepts a JSON `status` field. Restaurants
manage acceptance and readiness for their own orders. Assigned riders mark
pickup and delivery. Customers may cancel their own orders while placed.
Restaurants and admins may cancel before pickup. Acceptance requires a
successful payment. Cancellation does not issue a payment refund yet.

The READY transition writes an outbox event in the same database transaction.
The Compose `outbox` service publishes it to the `tomato:dispatch` Redis Stream.
Publication is at least once, so dispatch consumers must deduplicate by
`event_id` and recheck the order state. Stream consumer helpers support
pending-message recovery and dead lettering after five handler failures.
The dispatch worker handles rider selection, offer expiry, and retry sweeps.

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

See [production operation](docs/production.md) for the production Compose file,
required environment settings, identity provisioning, batching, and release checks.

### Dispatch, tracking, and support

Riders send `POST /api/riders/{rider_id}/location` about every five seconds.
Redis GEO stores the latest position and timestamp. Locations older than 60
seconds are excluded from dispatch. The dispatch worker offers a ready order to
the nearest candidate within 5 km. Offers expire after 30 seconds. Acceptance
locks the order and rider in PostgreSQL, checks capacity, and creates a unique
assignment. Multiple offers may be pending for a rider, with capacity checked
again at acceptance.

SSE clients connect to `GET /api/orders/{id}/track` for status, rider location,
and a basic ETA calculated at 20 km/h. It updates every two seconds when data
changes. This is a baseline estimate without live road routing.

`POST /api/support/ask` requires an authorized customer or admin, an order ID,
and a question. It calls the configured OpenAI model with a read-only order
lookup tool. Set `OPENAI_API_KEY`. Admin responses include a heuristic delay
classification, which is an operational signal rather than a verified cause.

### Tests and simulator

`pytest` runs local tests. The PostgreSQL dispatch-race integration test is
skipped unless `TEST_DATABASE_URL` points to a dedicated database migrated to
head. It covers idempotent concurrent acceptance, capacity races, offer expiry,
GPS freshness, payment verification, batching, delivery sequence, and SSE.

Enable `EVAL_ENABLED=true`, then run `python scripts/simulate.py` with the
development dependencies installed. It creates 200 orders and 100 moving
riders by default. Set `SIM_ORDERS`, `SIM_RIDERS`, and `BASE_URL` to adjust.
For a full 300-order run, set `SIM_ORDERS=300`. Use an isolated evaluation
stack with `EVAL_ENABLED=true BATCHING_ENABLED=true RATE_LIMIT_REQUESTS=10000`.
The simulator completes pickup and delivery so rider capacity is released.

### Deployment notes

Compose is for local development. In deployment, use managed PostgreSQL and
Redis with authentication, TLS, backups, and monitoring. Set unique secrets for
`JWT_SECRET` and `PAYMENT_WEBHOOK_SECRET`, disable `EVAL_ENABLED`, and only
provide `OPENAI_API_KEY` to the API service. Scale API, outbox, and dispatch
workers independently. Alert on readiness failures, stream pending counts,
dead-letter growth, dispatch latency, and stale rider-location rates.
Built-in HTTP metrics are process-local and should be scraped per API replica.
Rate limiting uses Redis counters and fails open during Redis outages.

### architectural decisions
- fastapi -> direct api support and native ai libraries 
- redis -> redis geo, redis queue
- lua scripts -> atomic and control over race conditions
- postgres -> rel. database. can later migrate to cockroachDB when scaling globally for better geo based partioning 
- python outbox worker 
