// Settings from the environment, with the defaults from apps/README.md.

export const config = {
  port: number('PORT', 8007),
  serverUrl: text('DURABLE_WORKFLOW_SERVER_URL', 'http://localhost:8080'),
  authToken: text('DURABLE_WORKFLOW_AUTH_TOKEN', 'dev-token'),
  namespace: text('DURABLE_WORKFLOW_NAMESPACE', 'default'),
  taskQueue: text('DURABLE_WORKFLOW_TASK_QUEUE', 'orders-typescript-fastify'),
  approvalTimeoutSeconds: number('ORDER_APPROVAL_TIMEOUT_SECONDS', 300),
};

function text(name: string, fallback: string): string {
  return process.env[name] || fallback;
}

function number(name: string, fallback: number): number {
  const value = text(name, String(fallback));
  if (!/^\d+$/.test(value)) throw new Error(`${name} must be a whole number, got "${value}"`);
  return Number(value);
}
