# rust-laravel

A [Laravel for Rust](https://laravel.com/rust) 0.4 app that runs the shared
order-approval scenario with the Durable Workflow Rust SDK,
[`durable-workflow`](https://crates.io/crates/durable-workflow) 6.10.0, through
its Laravel integration,
[`durable-workflow-laravel`](https://crates.io/crates/durable-workflow-laravel) 0.9.0.
The integration's service provider builds the client and the worker from
`DURABLE_WORKFLOW_*` settings, handlers inject it as `DurableWorkflow`, and
`laravel durable-workflow:work` runs the worker.

It started as `laravel new orders --rust` and keeps that layout. Orders live in
their workflows, so the app has no database, and its one page is a view rather
than an Inertia frontend.

## Run it

You need Rust 1.99 or later, Node.js 22.18 or later with npm, and Docker. From
the repository root:

```bash
scripts/dev rust-laravel       # the Server, then the app on http://localhost:8006
scripts/dev test rust-laravel  # the end-to-end scenario
```

`bin/dev` installs the npm packages, builds the app, creates `.env` with
`key:generate` on the first run, then runs `npm run dev`, the command that
`laravel dev` runs. It starts the web server and `durable-workflow:work`
together and rebuilds both when you edit the Rust code.

## What to read first

1. [`src/workflows/order_approval.rs`](src/workflows/order_approval.rs): the
   `orders.approval` workflow, its `status` query and the approval window, a
   `next_signal` wait with a durable timeout, followed by the three
   activities. A saga releases the inventory of a declined or cancelled order.
2. [`src/http/handlers/orders.rs`](src/http/handlers/orders.rs): `store`
   starts the workflow, `show` queries it or reads its result, `approve` sends
   the `approval` signal, and `cancel` asks the workflow to cancel.
3. [`src/app.rs`](src/app.rs): registers the service provider, which reads
   the shared settings below, and sets the app's port and default task queue.

## Use your own Server

Settings come from the environment or `.env`, and the integration reads them
itself:

```bash
export DURABLE_WORKFLOW_SERVER_URL=https://workflows.example.com
export DURABLE_WORKFLOW_AUTH_TOKEN=...
export DURABLE_WORKFLOW_NAMESPACE=default
export DURABLE_WORKFLOW_TASK_QUEUE=orders-rust-laravel
export ORDER_APPROVAL_TIMEOUT_SECONDS=300
apps/rust-laravel/bin/dev
```

The integration also reads separate `DURABLE_WORKFLOW_CLIENT_TOKEN` and
`DURABLE_WORKFLOW_WORKER_TOKEN`, which override the shared token, and its
other settings; see its
[README](https://github.com/durable-workflow/sdk-rust/tree/main/integrations/laravel).
With `APP_ENV=local`, a Server on localhost and no token set, it uses the local
Server's `dev-token`.

For production, build with `cargo build --release --locked` and set
`APP_ENV=production`, `APP_DEBUG=false`, `APP_URL` and `APP_KEY` (and
`SERVER_HOST=0.0.0.0` in a container). Run `target/release/orders` for the web
server and `target/release/orders durable-workflow:work` as its own long-lived
process.
