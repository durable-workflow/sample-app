<?php

namespace App\Activities;

use DurableWorkflow\Attribute\Activity;
use DurableWorkflow\Exception\ActivityFailure;
use DurableWorkflow\Worker\ActivityContext;
use Illuminate\Support\Str;

/**
 * The order's side effects. They run on the worker, outside the workflow, so
 * they could call a real inventory or payment service. Here they only return
 * generated IDs.
 */
class OrderActivities
{
    #[Activity('orders.reserve_inventory')]
    public function reserveInventory(ActivityContext $context, array $order): string
    {
        return 'res-'.Str::lower(Str::random(12));
    }

    #[Activity('orders.charge_payment')]
    public function chargePayment(ActivityContext $context, array $order): string
    {
        if ($order['item'] === 'declined') {
            // A declined card stays declined, so say that trying again won't help.
            // Any other error is tried again until the activity succeeds.
            throw ActivityFailure::nonRetryable('PaymentDeclined', 'The card was declined.');
        }

        // A retry can charge again. A real payment API takes a key that stays the
        // same, such as the order ID, and charges once.
        return 'pay-'.Str::lower(Str::random(12));
    }

    #[Activity('orders.release_inventory')]
    public function releaseInventory(ActivityContext $context, string $reservationId): void
    {
        //
    }
}
