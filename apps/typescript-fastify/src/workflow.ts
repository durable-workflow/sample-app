// The order-approval workflow, its `status` query and `approval` signal.

import {
  ActivityFailure,
  CancelledError,
  defineActivity,
  defineQuery,
  defineSignal,
  defineWorkflow,
} from '@durable-workflow/sdk/workflow';

/** Orders of $100 or more wait for a person to approve them. */
const APPROVAL_THRESHOLD_CENTS = 10_000;

/** The workflow's input. */
export interface Order {
  order_id: string;
  item: string;
  quantity: number;
  amount_cents: number;
  approval_timeout_seconds: number;
}

/** What the `status` query and the workflow result return. */
export interface OrderView {
  order_id: string;
  stage: 'reserving' | 'awaiting_approval' | 'charging' | 'completed' | 'rejected' | 'expired' | 'payment_failed' | 'cancelled';
  reservation_id: string | null;
  payment_id: string | null;
  app: string;
}

// A worker can be killed in the middle of an activity. The Server then starts the
// activity again after its time limit. Without a retry policy, the order would fail.
const activityOptions = { startToCloseTimeout: 30, retryPolicy: { maxAttempts: 5, backoffSeconds: [2] } };

export const reserveInventory = defineActivity<[order: Order], string>('orders.reserve_inventory', activityOptions);
export const chargePayment = defineActivity<[order: Order], string>('orders.charge_payment', activityOptions);
export const releaseInventory = defineActivity<[reservationId: string], void>('orders.release_inventory', activityOptions);

export const approval = defineSignal<[decision: { approved: boolean }]>('approval');
export const status = defineQuery<[], OrderView>('status');

export const approveOrder = defineWorkflow(
  'orders.approval',
  async (ctx, order: Order): Promise<OrderView> => {
    const view: OrderView = {
      order_id: order.order_id,
      stage: 'reserving',
      reservation_id: null,
      payment_id: null,
      app: 'typescript-fastify',
    };
    ctx.setQueryHandler(status, () => view);

    // The saga records how to undo each step once the step is done.
    const saga = ctx.saga();
    try {
      const reservationId = await ctx.activity(reserveInventory, order);
      view.reservation_id = reservationId;
      saga.addCompensation(releaseInventory, reservationId);

      if (order.amount_cents >= APPROVAL_THRESHOLD_CENTS) {
        view.stage = 'awaiting_approval';
        // Resolves with the signal's arguments, or with null when the durable
        // timeout ends first.
        const decision = await ctx.waitForSignal(approval, { timeout: order.approval_timeout_seconds });
        if (decision?.[0]?.approved !== true) {
          await ctx.activity(releaseInventory, reservationId);
          view.stage = decision === null ? 'expired' : 'rejected';
          return view;
        }
      }

      view.stage = 'charging';
      // The shield lets a started charge finish: a cancellation request that
      // arrives now is too late, and the order completes.
      view.payment_id = await ctx.cancellationShield(() => ctx.activity(chargePayment, order));
      view.stage = 'completed';
      return view;
    } catch (failure) {
      await saga.compensate(failure);
      if (failure instanceof ActivityFailure && failure.activityType === chargePayment.name) {
        view.stage = 'payment_failed';
        return view;
      }
      // Rethrown after the cleanup, so the run closes as cancelled.
      if (failure instanceof CancelledError) view.stage = 'cancelled';
      throw failure;
    }
  },
  { signals: [approval], queries: [status] },
);
