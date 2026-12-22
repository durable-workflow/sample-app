# go-laravel

The order-approval scenario on [Laravel for Go](https://laravel.com/go), with
the Durable Workflow Go SDK through its Laravel integration,
`go.durable-workflow.com/sdk/integrations/laravel` v0.14.0, on Laravel Go v0.4.0.
The app follows the
`laravel new` layout without the Inertia frontend: a server-rendered view, JSON
routes, an `Order` model in SQLite, and the workflow in `durable/`.

It needs Go 1.27, Node.js for `laravel dev`, and the
[Laravel CLI](https://laravel.com/go/docs/installation#installing-the-laravel-cli).

## Run it

From the repository root:

```bash
scripts/dev go-laravel        # the Server, then this app on http://localhost:8001
scripts/dev test go-laravel   # the shared end-to-end scenario
```

[`bin/dev`](bin/dev) creates `.env` and its `APP_KEY` on the first run,
migrates the database, then runs `laravel dev`. That starts the web server
and `laravel durable-workflow:work`, the integration's worker command, and
rebuilds both when a Go file changes. Ctrl+C or `SIGTERM` stops both.

## What to read first

1. [`durable/orders.go`](durable/orders.go): the `orders.approval` workflow,
   its `approval` signal and `status` query. The approval window is a durable
   condition wait with a timeout, and a saga releases the inventory of a
   declined or cancelled order.
2. [`durable/activities.go`](durable/activities.go): reserve inventory, charge
   payment and release inventory.
3. [`durable/durable.go`](durable/durable.go): `Register`, which
   [`bootstrap/app.go`](bootstrap/app.go) passes to `dwlaravel.New`.
4. [`handlers/orders/orders.go`](handlers/orders/orders.go) and
   [`routes/api.go`](routes/api.go): `POST /orders` starts the workflow with
   `dwlaravel.Start` and saves the order, `POST /orders/{order}/approval` sends
   the signal, `POST /orders/{order}/cancellation` asks the workflow to cancel,
   and `GET /orders/{order}` runs the query, or reads the result
   once the workflow has closed.

[`models/order.go`](models/order.go) saves each order with its workflow ID.
`client.SelectWorkflow` finds that workflow's current run on the Server, so
the app never stores run IDs.

## Use your own Server

Set the [shared settings](../README.md#configuration) in the environment or
in `.env`; the integration reads them itself. Its other settings, such as
separate `DURABLE_WORKFLOW_CLIENT_TOKEN` and `DURABLE_WORKFLOW_WORKER_TOKEN`,
work too; its
[README](https://github.com/durable-workflow/sdk-go/tree/main/integrations/laravel)
lists them. Then build one binary, as Laravel's
[deployment guide](https://laravel.com/go/docs/deployment) describes, and run
the server and the worker from it:

```bash
go build -o app .
./app migrate --force
./app durable-workflow:work &
./app
```
