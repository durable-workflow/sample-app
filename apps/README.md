# Apps

Each directory is an ordinary application on a popular stack that uses that
language's Durable Workflow SDK. They all implement the same order-approval
scenario, so you can compare them, and they share one Durable Workflow Server.

| App | Language | Framework | SDK |
| --- | --- | --- | --- |
| [`go-laravel`](go-laravel) | Go | [Laravel for Go](https://laravel.com/go) | `go.durable-workflow.com/sdk` with its Laravel integration |
| [`go-nethttp`](go-nethttp) | Go | `net/http` | `go.durable-workflow.com/sdk` |
| [`php-laravel`](php-laravel) | PHP | [Laravel](https://laravel.com) | `durable-workflow/sdk` |
| [`python-django`](python-django) | Python | [Django](https://www.djangoproject.com) | `durable-workflow` |
| [`rust-axum`](rust-axum) | Rust | [axum](https://github.com/tokio-rs/axum) | `durable-workflow` |
| [`rust-laravel`](rust-laravel) | Rust | [Laravel for Rust](https://laravel.com/rust) | `durable-workflow` with `durable-workflow-laravel` |
| [`typescript-fastify`](typescript-fastify) | TypeScript | [Fastify](https://fastify.dev) | `@durable-workflow/sdk` |

```bash
scripts/dev list              # the apps and their ports
scripts/dev rust-axum         # the Server, then the app and its worker
scripts/dev test rust-axum    # run the shared scenario against the app
scripts/dev down              # stop the Server (reset also deletes its data)
```

The Server listens on <http://localhost:8080> and serves Waterline, the
workflow UI, on <http://localhost:8080/waterline/>. Sign in to Waterline with
the Server token, `dev-token`. The Server image is pinned by
[`polyglot/qualified-artifact-tuple.json`](../polyglot/qualified-artifact-tuple.json).

## The scenario

An order reserves inventory. An order of $100 or more then waits for a person
to approve it. Approved and small orders are charged and complete. A rejected
order, or one nobody decides before the approval window closes, releases its
inventory instead.

Two orders stop halfway, and the workflow undoes the reservation before it ends:

- **The payment is declined.** Order an item named `declined`: its charge fails
  for good, the workflow releases the inventory, and the order ends as
  `payment_failed`.
- **The order is cancelled.** Cancel an order while it waits for approval: the
  workflow receives the request, releases the inventory, and the run closes as
  cancelled.

Each app does this with its SDK's saga, which records how to undo a step once
the step is done. See [Sagas](https://durable-workflow.com/docs/features/sagas).

The window is a durable timer: stop the worker, restart it later, and the order
still expires on time.

## Contract

Every app implements this contract exactly; [`e2e.py`](e2e.py) checks it.
Code inside each app follows its framework's conventions (routes or URLconfs,
controllers or handlers, a worker command, settings from the environment).

### Configuration

| Variable | Default | Meaning |
| --- | --- | --- |
| `PORT` | the app's port in `scripts/dev list` | HTTP port |
| `DURABLE_WORKFLOW_SERVER_URL` | `http://localhost:8080` | Server URL |
| `DURABLE_WORKFLOW_AUTH_TOKEN` | `dev-token` | Server bearer token |
| `DURABLE_WORKFLOW_NAMESPACE` | `default` | Namespace |
| `DURABLE_WORKFLOW_TASK_QUEUE` | `orders-<app>` | Task queue for the app's worker |
| `ORDER_APPROVAL_TIMEOUT_SECONDS` | `300` | Approval window |

Each app has an executable `bin/dev` that installs what it needs, then runs the
web server and the worker in the foreground until it receives `SIGTERM`.

### Workflow

- Workflow type `orders.approval`, started with workflow ID `order-<order_id>`
  on `DURABLE_WORKFLOW_TASK_QUEUE`.
- Input, one argument:
  `{"order_id": string, "item": string, "quantity": int, "amount_cents": int, "approval_timeout_seconds": int}`.
- Activities, in this order:
  1. `orders.reserve_inventory(order)` returns a reservation ID string.
  2. Only when `amount_cents >= 10000`: wait for the `approval` signal,
     `{"approved": bool}`, for at most `approval_timeout_seconds`.
  3. Approved or small: `orders.charge_payment(order)` returns a payment ID
     string. Rejected or expired: `orders.release_inventory(reservation_id)`.
- Every activity has a start-to-close timeout of 30 seconds and is tried until it
  succeeds, which is the default. An order therefore survives a worker that is
  killed in the middle of an activity.
- `orders.charge_payment` fails when `item` is `declined`, with a failure that is
  marked as not worth a retry. Without that mark, the Server would try the charge
  again and again, and the order would stay open. The workflow then runs
  `orders.release_inventory(reservation_id)` and returns the order view with the
  stage `payment_failed`.
- After a cancellation request, the workflow runs
  `orders.release_inventory(reservation_id)` and ends as cancelled. The worker
  has cooperative cancellation enabled, which delivers the request to the
  workflow.
- Query `status` and the workflow result both return the order view:
  `{"order_id": string, "stage": string, "reservation_id": string|null, "payment_id": string|null, "app": string}`.
  `stage` is one of `reserving`, `awaiting_approval`, `charging`, `completed`,
  `rejected`, `expired`, `payment_failed` or `cancelled`. `app` is the app's
  directory name. A cancelled run has no result, so its view comes from the
  query.

Activities simulate the side effects: they return generated IDs, and nothing
leaves the app.

### HTTP

| Request | Response |
| --- | --- |
| `GET /` | An HTML page to place an order, see its stage and approve, reject or cancel it |
| `GET /healthz` | `200` |
| `POST /orders` with `{"item": string, "quantity": int, "amount_cents": int}` | `202` with `{"order_id", "workflow_id", "run_id"}` |
| `GET /orders/{order_id}` | `200` with the order view: the `status` query while the workflow runs or when it was cancelled, otherwise its result; `404` for an unknown order |
| `POST /orders/{order_id}/approval` with `{"approved": bool}` | `202` with `{"order_id", "approved"}`; `404` for an unknown order; `409` once the order has closed |
| `POST /orders/{order_id}/cancellation`, no body | `202` with `{"order_id"}` once the request is recorded, and again when it is repeated; `404` for an unknown order; `409` when the order has closed in another way |

When the Server refuses a request for another reason, the app returns `502` with
the Server's message. Invalid order input returns `422`, and so does an approval
whose `approved` is missing or null. JSON requests and responses use
`application/json`.
