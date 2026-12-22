<?php

namespace App\Workflows;

use DurableWorkflow\Attribute\Query;
use DurableWorkflow\Attribute\Signal;
use DurableWorkflow\Attribute\Workflow;
use DurableWorkflow\Codec\AvroPayloadCodec;
use DurableWorkflow\Exception\ActivityFailed;
use DurableWorkflow\Worker\QueryContext;
use DurableWorkflow\Worker\Saga;
use DurableWorkflow\Worker\WorkflowContext;
use Illuminate\Support\Str;

/**
 * Reserves inventory, waits for approval on orders of $100 or more, then
 * charges the order or releases its inventory.
 *
 * The worker replays this method from the run's history after every step, so
 * it only decides what happens next; the activities do the work.
 */
class OrderApprovalWorkflow
{
    /**
     * A worker can be killed in the middle of an activity. The Server then starts
     * the activity again after its time limit. Without a retry policy, the order
     * would fail.
     */
    private const ACTIVITY_OPTIONS = [
        'start_to_close_timeout' => '30 seconds',
        'retry_policy' => ['max_attempts' => 5, 'backoff_seconds' => [2]],
    ];

    #[Workflow('orders.approval')]
    public function run(WorkflowContext $context, array $order): array
    {
        // The saga records how to undo each step once the step is done. run()
        // undoes the finished steps when a later one fails or a cancellation
        // request arrives, then rethrows; a cancelled run closes as cancelled.
        $reservationId = null;

        try {
            return $context->saga()->run(function (Saga $saga) use ($context, $order, &$reservationId): array {
                $reservationId = $context->activity('orders.reserve_inventory', [$order], self::ACTIVITY_OPTIONS);
                $saga->addCompensation('orders.release_inventory', [$reservationId], self::ACTIVITY_OPTIONS);

                return $this->charge($context, $order, $reservationId);
            });
        } catch (ActivityFailed $failure) {
            if ($failure->activityType !== 'orders.charge_payment') {
                throw $failure;
            }

            return self::view($order['order_id'], 'payment_failed', $reservationId);
        }
    }

    /** Charges the order, once a person has approved it if that's needed. */
    private function charge(WorkflowContext $context, array $order, string $reservationId): array
    {
        if ($order['amount_cents'] >= 10000) {
            // Wait for the first approval signal. The timeout is a durable timer:
            // it survives worker restarts and still fires on time.
            $decided = $context->waitCondition(
                fn (): bool => $context->signals('approval') !== [],
                key: 'approval',
                timeout: $order['approval_timeout_seconds'],
            );
            // signals() lists each signal's arguments; the first argument is the decision.
            $approved = $decided && $context->signals('approval')[0][0]['approved'];

            if (! $approved) {
                $context->activity('orders.release_inventory', [$reservationId], self::ACTIVITY_OPTIONS);

                return self::view($order['order_id'], $decided ? 'rejected' : 'expired', $reservationId);
            }
        }

        // The shield lets a started charge finish: a cancellation request that
        // arrives now is too late, and the order completes.
        $paymentId = $context->cancellationShield(
            fn () => $context->activity('orders.charge_payment', [$order], self::ACTIVITY_OPTIONS),
        );

        return self::view($order['order_id'], 'completed', $reservationId, $paymentId);
    }

    #[Signal('approval')]
    public function approval(array $decision): void
    {
        // Declares the signal; run() reads it from history with $context->signals().
    }

    /**
     * Where a running order is. A query reads the run's committed history,
     * not the workflow's memory, so it works the stage out from the events
     * that run() has recorded so far.
     */
    #[Query('status')]
    public function status(QueryContext $context): array
    {
        $codec = new AvroPayloadCodec;
        $stage = 'reserving';
        $reservationId = null;

        foreach ($context->history as $event) {
            $type = $event['event_type'] ?? null;
            $activity = $event['payload']['activity_type'] ?? null;

            if ($type === 'ActivityCompleted' && $activity === 'orders.reserve_inventory') {
                $reservationId = $codec->decodeEnvelope($event['payload']['result']);
            }

            $stage = match ([$type, $activity]) {
                ['ConditionWaitOpened', null] => 'awaiting_approval',
                ['TimerFired', null] => 'expired', // the approval window closed
                ['ActivityScheduled', 'orders.charge_payment'] => 'charging',
                ['ActivityFailed', 'orders.charge_payment'] => 'payment_failed',
                ['CooperativeCancellationDelivered', null] => 'cancelled',
                ['ActivityScheduled', 'orders.release_inventory'] => $stage === 'awaiting_approval' ? 'rejected' : $stage,
                default => $stage,
            };
        }

        return self::view(Str::after($context->workflowId, 'order-'), $stage, $reservationId);
    }

    private static function view(string $orderId, string $stage, ?string $reservationId, ?string $paymentId = null): array
    {
        return [
            'order_id' => $orderId,
            'stage' => $stage,
            'reservation_id' => $reservationId,
            'payment_id' => $paymentId,
            'app' => 'php-laravel',
        ];
    }
}
