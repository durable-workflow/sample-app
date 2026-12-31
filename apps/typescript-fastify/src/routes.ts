// HTTP handlers that start, signal and query order workflows.

import { randomUUID } from 'node:crypto';
import { readFile } from 'node:fs/promises';

import { type Client, ServerError, WorkflowQueryFailedError } from '@durable-workflow/sdk';
import type { FastifyInstance } from 'fastify';

import { config } from './config.ts';
import { approval, approveOrder, type OrderView, status } from './workflow.ts';

const newOrder = {
  type: 'object',
  required: ['item', 'quantity', 'amount_cents'],
  properties: {
    item: { type: 'string', pattern: String.raw`\S` },
    quantity: { type: 'integer', minimum: 1 },
    amount_cents: { type: 'integer', minimum: 1 },
  },
} as const;

const decision = {
  type: 'object',
  required: ['approved'],
  properties: { approved: { type: 'boolean' } },
} as const;

export async function routes(app: FastifyInstance, { client }: { client: Client }): Promise<void> {
  const page = await readFile(new URL('../static/index.html', import.meta.url), 'utf8');
  const workflow = (orderId: string) => client.handle<OrderView>(`order-${orderId}`);

  app.setErrorHandler<Error & { statusCode?: number }>((error, _request, reply) => {
    if (error instanceof ServerError) {
      if (error.status === 404) return reply.code(404).send({ message: 'order not found' });
      if (error.reason === 'run_not_active') return reply.code(409).send({ message: 'order is already closed' });
    }
    // Fastify answers 400 for a body that isn't JSON or doesn't match its schema.
    const code = error.statusCode === 400 ? 422 : (error.statusCode ?? 500);
    if (code < 500) return reply.code(code).send({ message: error.message });

    // The reason is for the log, not for the visitor.
    console.error('request failed:', error);
    if (error instanceof ServerError || error instanceof WorkflowQueryFailedError) {
      return reply.code(502).send({ message: 'the workflow server refused the request' });
    }
    return reply.code(500).send({ message: 'internal error' });
  });

  app.get('/', (_request, reply) => reply.type('text/html').send(page));
  app.get('/healthz', () => ({ status: 'ok' }));

  app.post<{ Body: { item: string; quantity: number; amount_cents: number } }>(
    '/orders',
    { schema: { body: newOrder } },
    async (request, reply) => {
      const { item, quantity, amount_cents } = request.body;
      const order_id = randomUUID();
      const started = await client.start(approveOrder, {
        workflowId: `order-${order_id}`,
        taskQueue: config.taskQueue,
        args: [{ order_id, item, quantity, amount_cents, approval_timeout_seconds: config.approvalTimeoutSeconds }],
      });
      return reply.code(202).send({ order_id, workflow_id: started.workflowId, run_id: started.runId });
    },
  );

  // The `status` query while the order runs, the workflow result once it closed.
  // A cancelled run has no result, and the query still answers for it.
  app.get<{ Params: { orderId: string } }>('/orders/:orderId', async (request) => {
    const order = workflow(request.params.orderId);
    const { isTerminal, status: state } = await order.describe();
    if (state === 'cancelled') return { ...(await order.query(status)), stage: 'cancelled' };
    return isTerminal ? order.result() : order.query(status);
  });

  app.post<{ Params: { orderId: string }; Body: { approved: boolean } }>(
    '/orders/:orderId/approval',
    { schema: { body: decision } },
    async (request, reply) => {
      const { orderId } = request.params;
      const { approved } = request.body;
      await workflow(orderId).signal(approval, { approved });
      return reply.code(202).send({ order_id: orderId, approved });
    },
  );

  // The workflow receives the request where it waits, and releases the
  // inventory before it ends.
  app.post<{ Params: { orderId: string } }>('/orders/:orderId/cancellation', async (request, reply) => {
    const { orderId } = request.params;
    await workflow(orderId).cancel();
    return reply.code(202).send({ order_id: orderId });
  });
}
