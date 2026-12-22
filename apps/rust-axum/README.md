# rust-axum

An [axum](https://github.com/tokio-rs/axum) 0.8 app on Tokio that runs the
shared order-approval scenario with the Durable Workflow Rust SDK,
[`durable-workflow`](https://crates.io/crates/durable-workflow) 6.10.0.
One binary serves the page and the JSON endpoints and runs the worker in the
same process. Orders live in their workflows, so there is no database.

## Run it

You need Rust 1.89 or later and Docker. From the repository root:

```bash
scripts/dev rust-axum       # the Server, then the app on http://localhost:8005
scripts/dev test rust-axum  # the end-to-end scenario
```

`bin/dev` runs `cargo run --locked`. SIGTERM or Ctrl+C stops the web server
and the worker together.

## What to read first

1. [`src/workflow.rs`](src/workflow.rs): the `orders.approval` workflow, its
   `status` query and the approval window, a `next_signal` wait with a
   durable timeout, followed by the three activities. A saga releases the
   inventory of a declined or cancelled order.
2. [`src/routes.rs`](src/routes.rs): `place_order` starts the workflow,
   `show_order` queries it or reads its result, `decide` sends the
   `approval` signal, and `cancel` asks the workflow to cancel.
3. [`src/main.rs`](src/main.rs): builds the client, registers the worker and
   runs it beside the axum server.

## Use your own Server

Settings come from the environment ([`src/config.rs`](src/config.rs)):

```bash
export DURABLE_WORKFLOW_SERVER_URL=https://workflows.example.com
export DURABLE_WORKFLOW_AUTH_TOKEN=...
export DURABLE_WORKFLOW_NAMESPACE=default
export DURABLE_WORKFLOW_TASK_QUEUE=orders-rust-axum
export ORDER_APPROVAL_TIMEOUT_SECONDS=300
apps/rust-axum/bin/dev
```

For production, build with `cargo build --release --locked` and run
`target/release/orders` with the same variables and `PORT`.
