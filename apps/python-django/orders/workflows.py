"""The order-approval workflow.

Workflow code is replayed from history, so it stays deterministic: side effects
go through activities, and waiting goes through the Server's durable timers.
"""

from durable_workflow import ActivityRetryPolicy, workflow
from durable_workflow.errors import ActivityFailed, WorkflowCancelled

APP = "python-django"
APPROVAL_THRESHOLD_CENTS = 10_000

# A worker can be killed in the middle of an activity. The Server then starts the
# activity again after its time limit. Without a retry policy, the order would fail.
ACTIVITY_OPTIONS = {
    "start_to_close_timeout": 30,
    "retry_policy": ActivityRetryPolicy(max_attempts=5, backoff_seconds=[2]),
}


@workflow.defn(name="orders.approval")
class OrderApproval:
    def __init__(self) -> None:
        self.view: dict = {}
        self.approved: bool | None = None

    @workflow.signal("approval")
    def approval(self, decision: dict) -> None:
        self.approved = bool(decision["approved"])

    @workflow.query("status")
    def status(self) -> dict:
        return self.view

    def run(self, ctx, order: dict):
        self.view = {
            "order_id": order["order_id"],
            "stage": "reserving",
            "reservation_id": None,
            "payment_id": None,
            "app": APP,
        }
        # The saga records how to undo each step once the step is done.
        saga = ctx.saga()
        try:
            return (yield from self.reserve_and_charge(ctx, order, saga))
        except ActivityFailed as failure:
            if failure.activity_type != "orders.charge_payment":
                raise
            yield from saga.compensate(failure)
            self.view["stage"] = "payment_failed"
            return self.view
        except WorkflowCancelled as cancellation:
            # Re-raised after the cleanup, so the run closes as cancelled.
            yield from saga.compensate(cancellation)
            self.view["stage"] = "cancelled"
            raise

    def reserve_and_charge(self, ctx, order: dict, saga):
        reservation_id = yield ctx.schedule_activity("orders.reserve_inventory", [order], **ACTIVITY_OPTIONS)
        self.view["reservation_id"] = reservation_id
        saga.add_compensation("orders.release_inventory", [reservation_id], **ACTIVITY_OPTIONS)

        if order["amount_cents"] >= APPROVAL_THRESHOLD_CENTS:
            self.view["stage"] = "awaiting_approval"
            # A durable timer bounds the wait: it fires on time even if the
            # worker restarts. False means the window closed with no decision.
            decided = yield ctx.wait_condition(
                lambda: self.approved is not None,
                key="approval",
                timeout=order["approval_timeout_seconds"],
            )
            if not decided or not self.approved:
                yield ctx.schedule_activity("orders.release_inventory", [reservation_id], **ACTIVITY_OPTIONS)
                self.view["stage"] = "rejected" if decided else "expired"
                return self.view

        self.view["stage"] = "charging"
        # The shield lets a started charge finish: a cancellation request that
        # arrives now is too late, and the order completes.
        with ctx.cancellation_shield():
            payment_id = yield ctx.schedule_activity("orders.charge_payment", [order], **ACTIVITY_OPTIONS)
        self.view.update(stage="completed", payment_id=payment_id)
        return self.view
