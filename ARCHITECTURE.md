# Tomato Live architecture

This document describes the implementation behind the [README](README.md) and
[problem statement](ps.md). PostgreSQL owns durable business state, Redis holds
live location and queue state, and separate Python processes handle HTTP,
outbox publication, and dispatch.

## Components and process boundaries

```mermaid
flowchart LR
    Customer[Customer]
    Restaurant[Restaurant]
    Rider[Rider]
    Admin[Operations admin]
    API[FastAPI API]
    PG[(PostgreSQL)]
    Geo[(Redis GEO and freshness)]
    Stream[(Redis Streams)]
    Publisher[Outbox publisher]
    Worker[Dispatch worker]
    Sweep[Five-second recovery sweep]
    AI[OpenRouter or OpenAI]

    Customer --> API
    Restaurant --> API
    Rider --> API
    Admin --> API
    API --> PG
    API --> Geo
    API --> AI
    PG --> Publisher
    Publisher --> Stream
    Stream --> Worker
    Worker --> PG
    Worker --> Geo
    Sweep --> Worker
    PG --> Sweep
    API -->|SSE snapshots| Customer
```

The API, publisher, and dispatch worker share one package and image. A dispatch
process runs a stream consumer and a periodic database sweep concurrently.
Additional worker processes share the consumer group and PostgreSQL locks.
Docker Compose runs the migration service before these processes start.

Tracking reads PostgreSQL and Redis every two seconds per subscriber. Redis
Pub/Sub was considered during design; the implemented transport is SSE backed
by periodic reads. This keeps reconnects simple while introducing per-subscriber
read work.

| Code boundary | Responsibility |
| --- | --- |
| `api/` | Request validation, authentication dependencies, HTTP and SSE contracts |
| `services/orders.py`, `transitions.py` | Ownership, idempotency, order state changes |
| `services/dispatch.py` | Offer creation and transactional acceptance |
| `services/location.py` | Redis GEO and freshness operations |
| `services/routing.py`, `tracking.py` | Batch feasibility, delivery sequence, ETA |
| `services/surge.py` | Local demand/capacity estimates and search policy |
| `api/support.py`, `services/support.py` | Model tool call, authorized lookup, factual answer rendering |
| `workers/` | Outbox publisher, stream recovery, dispatch sweep, operator provisioning |
| `models/`, `migrations/` | SQLAlchemy schema and Alembic migrations |
| `core/` | Settings, connections, JWT checks, middleware, errors |

## Data ownership

```mermaid
erDiagram
    USERS ||--o| RESTAURANTS : owns
    USERS ||--o| RIDERS : has_profile
    USERS ||--o{ ORDERS : places
    RESTAURANTS ||--o{ MENU_ITEMS : lists
    RESTAURANTS ||--o{ ORDERS : prepares
    ORDERS ||--|{ ORDER_ITEMS : contains
    MENU_ITEMS ||--o{ ORDER_ITEMS : referenced_by
    ORDERS ||--|| PAYMENTS : has
    PAYMENTS ||--o{ PAYMENT_EVENTS : receives
    ORDERS ||--o{ RIDER_OFFERS : offered_as
    RIDERS ||--o{ RIDER_OFFERS : receives
    ORDERS ||--o| ORDER_ASSIGNMENTS : assigned_once
    RIDERS ||--o{ ORDER_ASSIGNMENTS : carries
    USERS ||--o{ IDEMPOTENCY_KEYS : scopes
    ORDERS ||--o{ IDEMPOTENCY_KEYS : referenced_by
```

User roles distinguish customers, restaurants, riders, and admins. Restaurant
and rider profiles reference users, while customer IDs are user IDs. JWT
subjects identify users. Application authorization checks the profile or order
relationship appropriate to each operation.

Each order has one immutable restaurant association in the exposed API.
Creation validates that every menu item belongs to that restaurant, calculates
the total using Decimal prices, and snapshots item names and prices. There is
no separate restaurant-assignment algorithm.

Offers express a proposal; assignments express accepted work. The database
allows multiple offers and active orders for a rider, with capacity and
batching policy checked in the application transaction.

The outbox stores event type, JSON payload, and publication time. Its order ID
is inside the payload rather than a foreign-key column.

| PostgreSQL invariant | Enforcement |
| --- | --- |
| One assignment row per order | Unique `order_assignments.order_id` |
| One pending offer per order | Partial unique index where offer status is `PENDING` |
| One payment record per order | Unique payment order reference |
| One processing record per provider event ID | Unique payment event ID |
| Customer-scoped idempotency key | Unique `(user_id, key)` |
| Valid state values and basic amounts | Check constraints |
| Rider active count within capacity | Rider row lock plus count/recheck in acceptance |

The assignment uniqueness constraint currently applies across the order's
lifetime. Reassigning an already accepted delivery to another rider is outside
the implemented recovery flow.

### Redis state

| Key | Content and use |
| --- | --- |
| `tomato:riders:geo` | Latest rider coordinates for GEOSEARCH |
| `tomato:riders:seen` | Rider IDs scored by server receipt time |
| `tomato:dispatch` | Dispatch events consumed by group `dispatch-workers` |
| `tomato:dispatch:attempts` | Failed delivery attempt counters |
| `tomato:dispatch:dead-letter` | Messages that failed five handler attempts |
| `ratelimit:<digest>` | Fixed-window request count with expiry |

Freshness is checked during reads. Stale entries are excluded from matching
and tracking; they are not automatically deleted from the GEO index. Queue
retention, archived outbox rows, and stale location cleanup need operational
retention policies as the data set grows.

## Order creation, payment, and state

Order creation locks the customer user row before checking the idempotency
record. That serializes concurrent creations for the same customer. A canonical
request hash ignores menu-item ordering. The same key and request returns the
existing order; a changed request returns 409. Order, items, pending payment, and
idempotency record commit together.

Payment is a separate state dimension. A successful payment does not itself
accept an order. The owning restaurant requests acceptance after payment.

```mermaid
sequenceDiagram
    participant C as Customer
    participant API as API
    participant DB as PostgreSQL
    participant P as Payment provider
    participant R as Restaurant
    C->>API: POST order with Idempotency-Key
    API->>DB: Lock customer and check key
    API->>DB: Insert order, items, payment, key
    DB-->>API: Commit
    API-->>C: PLACED
    P->>API: Signed payment.succeeded
    API->>API: Verify raw-body HMAC and timestamp
    API->>DB: Lock payment, validate amount, insert unique event
    API->>DB: Set payment SUCCEEDED and commit
    R->>API: Request ACCEPTED
    API->>DB: Lock order and verify successful payment
    API-->>R: ACCEPTED
```

The signature covers the exact timestamp string, a period, and the raw request
body. The default tolerance is 300 seconds, including future timestamps within
that tolerance. Invalid signatures return 401. Amount mismatches and previously
processed events return 409. Event deduplication and the payment update share
one transaction.

Legal transitions are explicit. Restaurants manage acceptance and readiness.
Assigned riders manage pickup and delivery. Admins can request legal
transitions but still encounter payment and assignment gates. Customers can
cancel their own placed orders. The restaurant or admin can cancel through
READY. Delivered and cancelled states are terminal.

## Dispatch and acceptance

```mermaid
sequenceDiagram
    participant R as Restaurant
    participant API as API
    participant DB as PostgreSQL
    participant O as Outbox publisher
    participant Q as Redis Streams
    participant W as Dispatch worker
    participant G as Redis GEO
    participant D as Rider
    R->>API: Request READY
    API->>DB: Save READY and outbox event in one transaction
    DB-->>API: Commit
    API-->>R: Return order
    O->>DB: Lock unpublished events with SKIP LOCKED
    O->>Q: XADD order.ready
    O->>DB: Mark published and commit
    Q->>W: Deliver event
    W->>DB: Lock order and check existing work
    W->>G: Measure local fresh supply and discover candidates
    W->>DB: Create offer with expiry and pressure context
    W->>Q: Acknowledge successful handling
    D->>API: Accept offer
    API->>DB: Lock order, then rider; recheck offer and capacity
    API->>DB: Save assignment and route sequence; commit
    API-->>D: Assignment confirmed
```

The publisher locks batches of up to 100 rows. If Redis accepts a message but
the publisher fails before its PostgreSQL commit, the event can be published
again. Dispatch handles this by rechecking order state, existing assignment,
and the current pending offer under the order lock. There is no separate
processed-event-ID ledger for dispatch.

### Candidate selection

1. Lock the order and return if it is not READY or already has an assignment.
2. Return if its pending offer remains valid. Otherwise mark that offer expired.
3. Measure restaurant-local pressure and select the search radius.
4. Retrieve fresh riders in ascending straight-line distance.
5. Skip riders offered this order in the preceding two minutes.
6. Try to lock candidate rider rows with `SKIP LOCKED`.
7. Check active capacity, pending-offer limit, and batch compatibility.
8. Create an offer expiring in 30 seconds and save the pressure snapshot.

The pending-offer cap is twice the rider's remaining declared capacity, with
a minimum cap of two. This prevents one nearby rider from accumulating all
offers. Pending offers affect pressure estimates but do not create accepted
assignments.

If no candidate is found, the order remains READY. A five-second sweep revisits
unassigned orders without a live offer. The same sweep expires unanswered
offers and tries another eligible rider. The cooldown can delay reoffering to
the same rider when no alternatives exist.

### Concurrency guarantees

```mermaid
flowchart TD
    Accept[Accept request] --> OrderLock[Lock order row]
    OrderLock --> RiderLock[Lock rider row]
    RiderLock --> Retry{Same offer already accepted by this rider?}
    Retry -->|Yes| Existing[Return existing assignment]
    Retry -->|No| Valid{READY, pending, unexpired, unassigned?}
    Valid -->|No| Conflict[409 conflict]
    Valid -->|Yes| Capacity{Capacity and route compatible?}
    Capacity -->|No| Conflict
    Capacity -->|Yes| Commit[Accept offer and persist assignment and route]
```

Requests for the same order serialize on its row. Requests for different
orders competing for one rider serialize on the rider row. After acquiring the
locks, acceptance refreshes the offer and counts active assignments. The
unique order-assignment constraint is an additional database guard.

Capacity depends on all assignment writers following this transaction
protocol. Redis availability estimates do not authorize an assignment.
Acceptance checks expiry using server time, so a request after the deadline
fails even if the sweep has not yet marked the offer EXPIRED. A retry of the
same successfully accepted offer returns the existing assignment.

Pickup and delivery also take the rider lock to serialize route changes with
acceptance. Cancellation invalidates pending offers and deactivates an active
assignment. Cancellation does not trigger a refund.

## Location ingestion and online status

The rider posts GPS approximately every five seconds. Authorization verifies
the rider profile belongs to the token subject. The server supplies the
receipt timestamp.

A Lua script updates coordinates and the freshness score atomically and
rejects an update with an older server timestamp than the stored one. Timestamps
use whole seconds. GEOSEARCH returns nearby IDs; a batched freshness lookup
excludes scores at least 60 seconds old.

An offline rider is a query result, rather than a periodic durable state
transition. Live coordinates have no PostgreSQL write per ping. This keeps
the location write path focused on Redis, although authentication and profile
authorization still read PostgreSQL.

If Redis fails, the API cannot accept location writes and dispatch waits for
recovery. Fresh pings rebuild location state after data loss. Historical
delivery addresses are not substituted for live coordinates.

## Local surge policy

The neighborhood is a circle around the pickup restaurant using the base
dispatch radius. Indexed restaurant coordinates narrow the SQL read to a
bounding box; a haversine check excludes its corners.

Demand counts READY orders in that neighborhood that have neither an
assignment nor an unexpired pending offer. Supply considers fresh local rider
profiles and their active assignments:

- Without batching, an idle rider contributes at most one slot.
- With batching, capacity is capped at two orders.
- Active work already picked up or tied to a different restaurant contributes
  no extra slot for this restaurant.
- Live offers tentatively consume slots for the pressure estimate, capped by
  the rider's available slots.

```text
effective_slots = available_slots - pending_offer_slots
pressure = demand_orders / effective_slots

shortage = demand_orders > 0 and
           (effective_slots == 0 or pressure >= threshold)

search_radius = min(max_radius, base_radius * expansion_factor)
                when surge is enabled and shortage is true
```

The reported ratio is null when effective supply is zero. Defaults are a 5 km
base radius, 1.5 pressure threshold, 2x expansion, and a 15 km upper cap.
Consequently the default shortage search is 10 km.

Measurements are advisory and can change during concurrent processing.
Dispatch still checks the exact candidate route, offer limit, and capacity.
Offers record the measurements used, while the admin pressure endpoint reports
a fresh snapshot. Surge changes matching coverage without altering prices.

## Route-aware batching and ETA

Batching admits a second order only while the existing order is READY, with
the same restaurant and destinations within the configured separation limit.
The planner evaluates both drop-off permutations.

```mermaid
flowchart LR
    Pickup[Shared restaurant pickup] --> Choice{Evaluate both sequences}
    Choice --> AB[Customer A then customer B]
    Choice --> BA[Customer B then customer A]
    AB --> Limits[Check added time for each customer]
    BA --> Limits
    Limits --> Select[Shortest feasible sequence]
    Select --> Save[Save route positions at acceptance]
```

Travel time uses haversine distance divided by configured speed. A stop-service
buffer is added before subsequent drop-offs. Each customer's added minutes are
compared with their own direct restaurant-to-destination trip. Defaults are
20 km/h, two service minutes, a 2 km destination separation limit, and at most
five added minutes per customer.

The route comparison sums direct restaurant-to-customer legs for separate
deliveries and compares them with the combined route. It excludes return trips,
deadheading, and traffic. Rejection of an infeasible batch leaves ordinary
single-order matching available.

Assignments store delivery positions. The route endpoint reads that sequence
without optimizing it again. Both pickups must complete before a delivery is
marked complete, and earlier active stops must be delivered first. Cancellation
or delivery removes inactive stops from the remaining route.

ETA starts at fresh rider GPS. If any active order still needs pickup, it adds
the restaurant leg and pickup buffer, then walks the stored drop-off sequence
until reaching the requested order. No fresh GPS means no ETA.

The HTML viewer renders the route's waypoint coordinates and comparison data.
It requires the rider's token and retains no credentials in browser storage.
Its lines show waypoint connections rather than road directions.

## SSE tracking and AI support

The tracking endpoint authorizes access before opening the stream. Each
iteration loads the order and active route from PostgreSQL and location from
Redis, computes a snapshot, and compares it with the previous snapshot.

Changed data produces an `event: tracking` frame. Unchanged data produces a
heartbeat comment. The loop runs every two seconds. A terminal order sends its
current snapshot and closes. Reconnecting clients receive current state;
historical event replay and Last-Event-ID resumption are not implemented.

When Redis is unavailable, tracking can still report order status with null
GPS/ETA and `tracking_unavailable=true`.

```mermaid
sequenceDiagram
    participant C as Customer or admin
    participant API as Support API
    participant M as Model provider
    participant T as Authorized order lookup
    C->>API: Ask about order
    API->>T: Verify order access
    API->>M: Question and get_order_state tool schema
    M-->>API: Tool call
    API->>T: Read actual order, payment and tracking facts
    T-->>API: Verified facts
    API->>API: Render factual status and ETA
    API-->>C: Grounded answer and order data
```

OpenRouter takes precedence when its key is configured; otherwise the client
uses OpenAI. The model is forced to request the authorized order lookup tool.
Unknown tool names are rejected. Model-generated status or delay prose is not
used as the customer answer. The backend renders the result directly from
verified facts.

Provider failures return 503. Admin responses add heuristic labels based on
order state and age since placement. These are operational classifications,
not recorded causes or measurements of time spent in the current state.

## Failure handling and operating boundaries

| Failure or race | Implemented response |
| --- | --- |
| Client repeats order creation | Customer lock, request hash, and unique key return the existing order |
| Publisher fails before Redis publication | Unpublished outbox row remains for retry |
| Publisher fails after XADD but before commit | Event may repeat; dispatch rechecks durable state |
| Worker dies before acknowledgment | Pending message can be reclaimed after 30 seconds idle |
| Handler repeatedly fails | After five failures, atomically dead-letter and acknowledge the message |
| Order still needs dispatch after queue trouble | Database sweep revisits eligible READY orders |
| Rider ignores an offer | Deadline blocks late acceptance; sweep offers to another candidate |
| Two requests compete for rider capacity | Rider lock serializes active-count checks |
| Redis fails during tracking | Status remains available, GPS and ETA become unavailable |
| Redis fails during rate limiting | Middleware logs the failure and allows the request |
| Model provider fails | Support returns 503 without inventing order facts |

The sweep is independent of stream retry limits, so dead-lettering a message
does not permanently abandon its order. PostgreSQL remains essential for
business writes and authorization. The outbox publisher retries with
exponential delay up to 30 seconds; stream reconnection waits three seconds.

Rate limiting uses one Redis fixed-window counter per hash of the authorization
header, or client address when no header exists. The default is 120 requests
per 60 seconds. Only liveness and readiness bypass it. This is a basic limiter,
not a substitute for perimeter protection.

Request logs include a generated request ID, method, path, status, and latency.
Metrics are process-local HTTP counters keyed by route template. Dedicated
queue-lag, assignment-latency, and worker-health metrics are future work.

## Deployment and scaling roadmap

The development Compose stack has local PostgreSQL and Redis. The evaluation
overlay isolates their data and enables the exact test hooks required by the
brief. The production Compose file uses an externally supplied image and
managed connection strings, with migrations preceding application processes.
See [production operation](docs/production.md) for environment and proxy setup.

API and dispatch processes can scale independently. The next changes should
follow observed bottlenecks:

The optional `INLINE_WORKERS=true` mode starts the same outbox and dispatch
coroutines inside the API lifespan. It exists for free web tiers that suspend
the full service while idle and do not offer free background workers. A sleep
stops queue processing; the durable outbox and READY-order sweep recover work
after wake-up. Normal Compose and paid deployments leave this setting off and
run workers as separate processes.

| Trigger | Proposed evolution |
| --- | --- |
| Many tracking subscribers amplify database reads | Publish committed status/location changes to a shared fanout layer while retaining snapshot recovery |
| Spatial demand queries or one GEO index become expensive | City-scoped keys and queues, then neighborhood cells such as H3 with neighboring-cell searches |
| Two-stop heuristics stop meeting delivery expectations | Road routing, measured service times, traffic ETA, and deadline-aware matching |
| Independent teams or workloads need separate releases | Extract location, dispatch, or tracking modules behind explicit contracts |
| Event retention and analytics outgrow the queue setup | Evaluate a durable event backbone and separate historical storage |
| Cross-region writes become a product requirement | Evaluate database partitioning and distributed SQL against actual consistency and geospatial needs |

H3, Kafka, ML ETA, automatic repositioning, and a migration to CockroachDB remain
future options. The current local-circle policy also lacks hysteresis and does not rebalance supply
between neighborhoods.

The [Uber fulfillment](https://www.uber.com/us/en/blog/fulfillment-platform-rearchitecture/)
and [H3](https://www.uber.com/se/en/blog/h3/) articles informed the domain
separation and geographic roadmap. Swiggy's
[assignment-zone work](https://medium.com/swiggy-bytes/logistic-zones-for-assignment-48d9ce06c4a8)
and [batching discussion](https://medium.com/swiggy-bytes/the-swiggy-delivery-challenge-part-two-f095930816e3)
informed local matching and customer delay limits. The implemented algorithms
remain deliberately bounded for this brief.
