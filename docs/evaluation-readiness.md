# Evaluation readiness

Tested against ps.md using PostgreSQL 16, Redis 7, Python 3.12, an API process,
an outbox publisher, and dispatch workers in an isolated Docker Compose project.
The final HTTP acceptance run passed 94 checks, including actual 30-second
offer expiry and 60-second rider silence. All 53 regression tests passed.

| Checklist area | Verification | Result |
| --- | --- | --- |
| API and auth | JWT rejection, missing authentication, role checks, customer/restaurant/rider ownership, input errors, OpenAPI | Pass locally |
| State and idempotency | Every illegal state transition, concurrent order retries, key/payload conflicts, cancellation, terminal-state rejection | Pass |
| Location store | Redis GEO queries, invalid coordinates, actual 61-second silence, eligibility restored by fresh ping | Pass |
| Dispatch | Nearest rider, actual offer expiry, late acceptance rejection, reassignment, concurrent accepts, capacity race | Pass |
| Tracking and ETA | Real HTTP SSE stream, changed GPS observation, updated ETA, terminal stream closure, batch delivery position | Pass |
| Payment | Raw-body signature validation, forged/stale signatures, amount mismatch, concurrent replay | Pass |
| AI support | Forced authorized tool lookup, customer access checks, deterministic answer from actual tool facts, mocked provider | Provider connectivity unverified |
| Engineering | 53 tests, Alembic schema check, Ruff F checks, Docker image build, isolated evaluator configuration | Pass locally |
| Bonus | Route-aware two-order batching, local surge policy, Redis rate limiting | Covered by integration tests |

The current surge-aware build completed 300 orders with 100 moving riders in
14.95 seconds with one dispatch worker. A second run with two dispatch workers
completed another 300 in 13.10 seconds. Database checks found no duplicate order
assignments or active capacity overruns. The tests also race multiple accepts
for a capacity-one rider and assert that only one assignment is created.

These are synthetic runs with immediate preparation, pickup, and delivery.
They validate dispatch throughput and lifecycle behavior rather than physical
delivery times. Existing published workload results are local measurements.

## Fixes made during evaluation preparation

- Duplicate payment event IDs now return 409 and leave payment state unchanged,
  matching the checklist's requirement to reject replays.
- Customer support answers use verified tool facts, preventing model prose
  from substituting a different order status or ETA.
- Evaluation environment settings allow the required actor hook and published
  webhook secret while still requiring a private JWT secret and explicit hosts.
- Container probes use HEALTHCHECK_HOST to pass hostname validation.
- Docker build context excludes .env.production.

## Reproducing the HTTP checks

Start the isolated stack and install the project's development dependencies:

```sh
docker compose -p tomato-eval -f compose.yaml -f compose.evaluation.yaml up --build -d
BASE_URL=http://localhost:18000 python scripts/evaluate.py
BASE_URL=http://localhost:18000 SIM_LAT=30 SIM_ORDERS=300 SIM_RIDERS=100 python scripts/simulate.py
```

The HTTP checker creates disposable actors and waits for real offer and rider
timeouts. It takes over a minute and chooses a fresh geographic area for each
run to avoid pending orders from earlier tests. The project has separate
PostgreSQL and Redis instances and binds only to localhost.

## Before sharing a public URL

Set ENVIRONMENT=evaluation, EVAL_ENABLED=true, the required
PAYMENT_WEBHOOK_SECRET=whsec_aiopen_r2_test, a private JWT_SECRET, explicit
TRUSTED_HOSTS, HEALTHCHECK_HOST, and OPENAI_API_KEY. Adjust rate limits to
accommodate evaluator traffic. See production.md for deployment instructions.

Exercise both support questions against the live provider before submission.
The automated suite mocks provider responses and cannot verify credentials,
quota, model availability, or network access.

Public HTTPS connectivity, reverse-proxy SSE buffering/timeouts, GitHub repo
visibility, and creation after brief unlock have not been verified by these
local tests. The problem statement does not specify the full order-creation
request schema; this implementation's schema and restaurant/menu setup are
documented in OpenAPI and the README.
