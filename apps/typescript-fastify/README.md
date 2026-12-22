# typescript-fastify

A [Fastify](https://fastify.dev) 5 app that runs the shared order-approval
scenario with the Durable Workflow TypeScript SDK,
[`@durable-workflow/sdk`](https://www.npmjs.com/package/@durable-workflow/sdk)
0.5.1. One Node.js process serves the page and the JSON endpoints and runs the
worker. Orders live in their workflows, so there is no database. Node.js runs
the TypeScript files directly, so there is no build step.

## Run it

You need Node.js 22.18 or later and Docker. From the repository root:

```bash
scripts/dev typescript-fastify       # the Server, then the app on http://localhost:8007
scripts/dev test typescript-fastify  # the end-to-end scenario
```

`bin/dev` runs `npm ci`, then `node src/main.ts`. SIGTERM or Ctrl+C stops the
web server and the worker together. `npm run typecheck` checks the types.

## What to read first

1. [`src/workflow.ts`](src/workflow.ts): the `orders.approval` workflow, its
   `status` query and the approval window, a `waitForSignal` with a durable
   timeout. A saga releases the inventory of a declined or cancelled order.
2. [`src/activities.ts`](src/activities.ts): the three activities.
3. [`src/routes.ts`](src/routes.ts): `POST /orders` starts the workflow,
   `GET /orders/:orderId` queries it or reads its result,
   `POST /orders/:orderId/approval` sends the `approval` signal, and
   `POST /orders/:orderId/cancellation` asks the workflow to cancel.
4. [`src/main.ts`](src/main.ts): builds the client and the worker, and runs the
   worker beside the Fastify server.

## Use your own Server

Settings come from the environment ([`src/config.ts`](src/config.ts)):

```bash
export DURABLE_WORKFLOW_SERVER_URL=https://workflows.example.com
export DURABLE_WORKFLOW_AUTH_TOKEN=...
export DURABLE_WORKFLOW_NAMESPACE=default
export DURABLE_WORKFLOW_TASK_QUEUE=orders-typescript-fastify
export ORDER_APPROVAL_TIMEOUT_SECONDS=300
apps/typescript-fastify/bin/dev
```

For production, install with `npm ci --omit=dev --ignore-scripts` and run `node src/main.ts` with
the same variables and `PORT`.
