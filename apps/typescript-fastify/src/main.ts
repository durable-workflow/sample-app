// A Fastify app whose orders are Durable Workflow workflows. The web server and
// the worker that runs the workflow and its activities share this process.

import { Client } from '@durable-workflow/sdk/client';
import { Worker } from '@durable-workflow/sdk/worker';
import Fastify from 'fastify';

import { activities } from './activities.ts';
import { config } from './config.ts';
import { routes } from './routes.ts';
import { approveOrder } from './workflow.ts';

const connection = { endpoint: config.serverUrl, token: config.authToken, namespace: config.namespace };

// Fastify would turn "false" or null into a boolean before it checks the schema.
const app = Fastify({ ajv: { customOptions: { coerceTypes: false } } });
await app.register(routes, { client: new Client(connection) });

const worker = new Worker({
  ...connection,
  taskQueue: config.taskQueue,
  workflows: [approveOrder],
  activities,
  logger: console,
});

// Ctrl+C or SIGTERM stops the web server first: a request that asks a workflow
// for its status still needs the worker for the answer.
const shutdown = new AbortController();
for (const signal of ['SIGINT', 'SIGTERM'] as const) {
  process.once(signal, () => void app.close().finally(() => shutdown.abort()));
}

await app.listen({ host: '0.0.0.0', port: config.port });
console.log(`typescript-fastify on http://localhost:${config.port}, worker polling ${config.taskQueue}`);

// Returns after a clean shutdown, and throws when the Server refuses the worker.
try {
  await worker.run({ signal: shutdown.signal });
} finally {
  await app.close();
}
