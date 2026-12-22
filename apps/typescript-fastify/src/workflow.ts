// The order-approval workflow, its `status` query and `approval` signal.

import { defineActivity, defineQuery, defineSignal, defineWorkflow } from '@durable-workflow/sdk/workflow';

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
  stage: 'reserving' | 'awaiting_approval' | 'charging' | 'completed' | 'rejected' | 'expired';
  reservation_id: string | null;
  payment_id: string | null;
  app: string;
}

export const reserveInventory = defineActivity<[order: Order], string>('orders.reserve_inventory');
export const chargePayment = defineActivity<[order: Order], string>('orders.charge_payment');
export const releaseInventory = defineActivity<[reservationId: string], void>('orders.release_inventory');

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

    const reservationId = await ctx.activity(reserveInventory, order);
    view.reservation_id = reservationId;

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
    view.payment_id = await ctx.activity(chargePayment, order);
    view.stage = 'completed';
    return view;
  },
  { signals: [approval], queries: [status] },
);
