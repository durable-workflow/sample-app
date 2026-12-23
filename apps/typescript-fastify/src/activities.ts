// The activities simulate side effects: they return generated IDs.

import { randomUUID } from 'node:crypto';

import { ApplicationFailure } from '@durable-workflow/sdk';
import { implementActivity } from '@durable-workflow/sdk/worker';

import { chargePayment, releaseInventory, reserveInventory } from './workflow.ts';

export const activities = [
  implementActivity(reserveInventory, async (_ctx, order) => {
    const reservationId = `res-${randomUUID()}`;
    console.log(`reserved ${order.quantity} x ${order.item} for order ${order.order_id}: ${reservationId}`);
    return reservationId;
  }),
  implementActivity(chargePayment, async (_ctx, order) => {
    // A real payment API needs a key that stays the same when the activity is
    // retried, so it charges once: pass it ctx.activityExecutionId.
    if (order.item === 'declined') {
      // A declined card stays declined, so say that trying again won't help.
      // Any other error is tried again until the activity succeeds.
      throw ApplicationFailure.nonRetryable('the card was declined', 'PaymentDeclined');
    }
    const paymentId = `pay-${randomUUID()}`;
    console.log(`charged ${order.amount_cents} cents for order ${order.order_id}: ${paymentId}`);
    return paymentId;
  }),
  implementActivity(releaseInventory, async (_ctx, reservationId) => {
    console.log(`released ${reservationId}`);
  }),
];
