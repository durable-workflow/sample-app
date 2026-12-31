import json
import logging
import uuid

from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST
from durable_workflow.errors import DurableWorkflowError, ServerError, SignalFailed, WorkflowNotFound

from .client import durable_workflow_client, workflow_id

logger = logging.getLogger(__name__)

# A cancelled run has no result; the status query still answers for it.
WITH_RESULT = {"completed", "failed", "terminated", "timed_out", "continued"}


@require_GET
def index(request):
    return render(request, "orders/index.html")


@require_GET
def healthz(request):
    return HttpResponse("ok", content_type="text/plain")


# The JSON endpoints use no cookie or session, so CSRF has nothing to protect.
@csrf_exempt  # NOSONAR
@require_POST
async def place_order(request):
    order = parse_order(request.body)
    if order is None:
        return JsonResponse({"error": "item, quantity >= 1 and amount_cents >= 1 are required"}, status=422)
    order["order_id"] = uuid.uuid4().hex
    order["approval_timeout_seconds"] = settings.ORDER_APPROVAL_TIMEOUT_SECONDS

    async with durable_workflow_client() as client:
        handle = await client.start_workflow(
            workflow_type="orders.approval",
            workflow_id=workflow_id(order["order_id"]),
            task_queue=settings.DURABLE_WORKFLOW_TASK_QUEUE,
            input=[order],
            # Give the run room to finish after the approval window closes.
            run_timeout_seconds=order["approval_timeout_seconds"] + 600,
            execution_timeout_seconds=order["approval_timeout_seconds"] + 600,
        )
    return JsonResponse(
        {"order_id": order["order_id"], "workflow_id": handle.workflow_id, "run_id": handle.run_id},
        status=202,
    )


@require_GET
async def order_detail(request, order_id):
    async with durable_workflow_client() as client:
        order = client.get_workflow_handle(workflow_id(order_id))
        try:
            execution = await order.describe()
            if execution.status in WITH_RESULT:
                return JsonResponse(await order.result())
            # While it runs, the worker answers the query from the workflow's state.
            receipt = await order.query("status")
            view = receipt["result"]
            if execution.status == "cancelled":
                view["stage"] = "cancelled"
            return JsonResponse(view)
        except WorkflowNotFound:
            return JsonResponse({"error": "order not found"}, status=404)
        except DurableWorkflowError as error:
            return refusal(error)


@csrf_exempt  # NOSONAR
@require_POST
async def decide_approval(request, order_id):
    try:
        approved = json.loads(request.body)["approved"]
    except (ValueError, KeyError, TypeError):
        approved = None
    if not isinstance(approved, bool):
        return JsonResponse({"error": "approved must be true or false"}, status=422)

    async with durable_workflow_client() as client:
        order = client.get_workflow_handle(workflow_id(order_id))
        try:
            await order.signal("approval", [{"approved": approved}])
        except WorkflowNotFound:
            return JsonResponse({"error": "order not found"}, status=404)
        except SignalFailed as error:
            return refusal(error, error.reason)
    return JsonResponse({"order_id": order_id, "approved": approved}, status=202)


@csrf_exempt  # NOSONAR
@require_POST
async def cancel_order(request, order_id):
    async with durable_workflow_client() as client:
        try:
            # The workflow receives the request where it waits, and releases
            # the inventory before it ends.
            await client.get_workflow_handle(workflow_id(order_id)).cancel()
        except WorkflowNotFound:
            return JsonResponse({"error": "order not found"}, status=404)
        except ServerError as error:
            return refusal(error, error.reason())
    return JsonResponse({"order_id": order_id}, status=202)


def refusal(error, reason=None):
    """409 when the order's run has closed, otherwise 502. The reason is for the log, not for the visitor."""
    if reason == "run_not_active":
        return JsonResponse({"error": "order is already closed"}, status=409)
    logger.error("durable workflow request failed", exc_info=error)
    return JsonResponse({"error": "the workflow server refused the request"}, status=502)


def parse_order(body):
    try:
        data = json.loads(body)
        item, quantity, amount_cents = data["item"], data["quantity"], data["amount_cents"]
    except (ValueError, KeyError, TypeError):
        return None
    if not (isinstance(item, str) and item.strip()):
        return None
    for number in (quantity, amount_cents):
        if not isinstance(number, int) or isinstance(number, bool):
            return None
    if quantity < 1 or amount_cents < 1:
        return None
    return {"item": item.strip(), "quantity": quantity, "amount_cents": amount_cents}
