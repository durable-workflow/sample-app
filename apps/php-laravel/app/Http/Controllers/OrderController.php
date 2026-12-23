<?php

namespace App\Http\Controllers;

use App\Workflows\OrderApprovalWorkflow;
use DurableWorkflow\Bridge\Laravel\LaravelWorkflowClientInterface;
use Illuminate\Http\JsonResponse;
use Illuminate\Http\Request;
use Illuminate\Support\Str;

/**
 * Each order is one workflow run with the ID order-{order_id}. The
 * Server's 404 and 409 for that ID become the response; see bootstrap/app.php.
 */
class OrderController extends Controller
{
    public function __construct(private LaravelWorkflowClientInterface $workflows)
    {
    }

    public function store(Request $request): JsonResponse
    {
        $order = [
            'order_id' => Str::lower(Str::ulid()),
            ...$request->validate([
                'item' => ['required', 'string', 'max:200'],
                'quantity' => ['required', 'integer', 'min:1'],
                'amount_cents' => ['required', 'integer', 'min:1'],
            ]),
            'approval_timeout_seconds' => config('orders.approval_timeout_seconds'),
        ];

        $workflow = $this->workflows->start(OrderApprovalWorkflow::class, [$order], "order-{$order['order_id']}");

        return response()->json([
            'order_id' => $order['order_id'],
            'workflow_id' => $workflow->workflowId,
            'run_id' => $workflow->selectedRunId,
        ], 202);
    }

    public function show(string $orderId): JsonResponse
    {
        $workflow = $this->workflows->handle(OrderApprovalWorkflow::class, "order-{$orderId}");

        // A running order answers the status query; a closed one returns its
        // result. A cancelled one has no result, and still answers the query.
        $run = $workflow->describe();
        $order = $run->isTerminal && $run->status !== 'cancelled' ? $workflow->result() : $workflow->query('status');
        if ($run->status === 'cancelled') {
            $order['stage'] = 'cancelled';
        }

        return response()->json($order);
    }

    public function approve(Request $request, string $orderId): JsonResponse
    {
        $approved = (bool) $request->validate(['approved' => ['required', 'boolean']])['approved'];

        $this->workflows->handle(OrderApprovalWorkflow::class, "order-{$orderId}")
            ->signal('approval', [['approved' => $approved]]);

        return response()->json(['order_id' => $orderId, 'approved' => $approved], 202);
    }

    /**
     * The workflow receives the request where it waits, and releases the
     * inventory before it ends.
     */
    public function cancel(string $orderId): JsonResponse
    {
        $this->workflows->handle(OrderApprovalWorkflow::class, "order-{$orderId}")->cancel();

        return response()->json(['order_id' => $orderId], 202);
    }
}
