# go-nethttp

The order-approval scenario on Go's standard library: `net/http` routing and
`html/template`. Its one dependency is the Durable Workflow Go SDK,
`go.durable-workflow.com/sdk` v1.21.6. It needs Go 1.26 or newer.

## Run it

From the repository root:

```bash
scripts/dev go-nethttp        # the Server, then this app on http://localhost:8002
scripts/dev test go-nethttp   # the shared end-to-end scenario
```

[`bin/dev`](bin/dev) builds one binary and runs it twice: `go-nethttp serve`
is the web app and `go-nethttp worker` runs the workflow and its activities.
Ctrl+C or `SIGTERM` stops both.

## What to read first

1. [`workflow.go`](workflow.go): the `orders.approval` workflow, its `approval`
   signal and `status` query, and the registry that the worker serves. The
   approval window is a durable condition wait with a timeout, and a
   saga releases the inventory of a declined or cancelled order.
2. [`activities.go`](activities.go): reserve inventory, charge payment and
   release inventory.
3. [`handlers.go`](handlers.go): `POST /orders` starts the workflow,
   `POST /orders/{id}/approval` sends the signal, `POST /orders/{id}/cancellation`
   asks the workflow to cancel, and `GET /orders/{id}` runs the query, or reads
   the result once the workflow has closed.
4. [`main.go`](main.go): settings from the environment and the worker.

The app stores nothing itself. Each order's workflow ID is `order-<order_id>`,
and `client.SelectWorkflow` finds that workflow's current run on the Server, so
any `serve` process, including one restarted later, can answer for any order.

## Use your own Server

Set the [shared settings](../README.md#configuration) and start both
processes wherever you deploy them:

```bash
go build -o go-nethttp .
export DURABLE_WORKFLOW_SERVER_URL=https://workflows.example.com
export DURABLE_WORKFLOW_AUTH_TOKEN=your-token
./go-nethttp worker &
PORT=8002 ./go-nethttp serve
```

`DURABLE_WORKFLOW_NAMESPACE`, `DURABLE_WORKFLOW_TASK_QUEUE` (default
`orders-go-nethttp`) and `ORDER_APPROVAL_TIMEOUT_SECONDS` (default `300`) are
read the same way. Run as many workers as you like on the same task queue.
