"""Activities: the order's side effects. They run on the worker and may be retried.

These simulate an inventory and a payment service by returning generated IDs.
"""

import uuid

from durable_workflow import activity
from durable_workflow.errors import ActivityFailure


@activity.defn(name="orders.reserve_inventory")
def reserve_inventory(order: dict) -> str:
    return f"res-{uuid.uuid4().hex[:12]}"


@activity.defn(name="orders.charge_payment")
def charge_payment(order: dict) -> str:
    if order["item"] == "declined":
        # A declined card stays declined, so say that trying again won't help.
        # Any other error is tried again until the activity succeeds.
        raise ActivityFailure("PaymentDeclined", "the card was declined", non_retryable=True)
    # A retry can charge again. A real payment API takes a key that stays the
    # same, such as the order ID, and charges once.
    return f"pay-{uuid.uuid4().hex[:12]}"


@activity.defn(name="orders.release_inventory")
def release_inventory(reservation_id: str) -> None:
    # Nothing to undo in this simulation; a real app calls its inventory service.
    return None
