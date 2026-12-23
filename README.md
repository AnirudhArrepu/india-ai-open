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
state. Restaurant acceptance is part of the next state-machine stage.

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
The actual rider selection and offer handler is planned for Stage 7.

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
