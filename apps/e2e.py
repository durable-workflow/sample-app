"""Check one app against the shared order-approval contract in apps/README.md.

Usage: python3 -I apps/e2e.py http://localhost:8005 --app rust-axum --approval-timeout 8

It also reads each order's history from the Server at DURABLE_WORKFLOW_SERVER_URL,
because only the history proves that an order was charged once or released.

Standard library only, so it runs anywhere the apps do.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

STAGES = {"reserving", "awaiting_approval", "charging", "completed", "rejected", "expired", "payment_failed", "cancelled"}
RESERVE, CHARGE, RELEASE = "orders.reserve_inventory", "orders.charge_payment", "orders.release_inventory"
JSON = "application/json"
FINAL = {"completed", "rejected", "expired", "payment_failed", "cancelled"}


class Failure(Exception):
    pass


def request(base: str, method: str, path: str, body: Any = None) -> tuple[int, Any]:
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(base + path, data=data, method=method)
    req.add_header("Accept", JSON)
    if data is not None:
        req.add_header("Content-Type", JSON)
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            status, raw, kind = response.status, response.read(), response.headers.get("Content-Type", "")
    except urllib.error.HTTPError as error:
        status, raw, kind = error.code, error.read(), error.headers.get("Content-Type", "")
    if "json" in kind and raw:
        return status, json.loads(raw)
    return status, raw.decode(errors="replace")


def expect(condition: bool, message: str) -> None:
    if not condition:
        raise Failure(message)


def wait_until_ready(base: str, seconds: float) -> None:
    deadline = time.monotonic() + seconds
    last = "no response"
    while time.monotonic() < deadline:
        try:
            status, _ = request(base, "GET", "/healthz")
            if status == 200:
                return
            last = f"HTTP {status}"
        except OSError as error:  # includes URLError
            last = str(error)
        time.sleep(1)
    raise Failure(f"{base}/healthz was not ready after {seconds:.0f}s: {last}")


def place(base: str, amount_cents: int, item: str = "lamp") -> str:
    status, body = request(base, "POST", "/orders", {"item": item, "quantity": 2, "amount_cents": amount_cents})
    expect(status == 202, f"POST /orders returned {status}: {body}")
    expect(isinstance(body, dict), f"POST /orders did not return JSON: {body}")
    for key in ("order_id", "workflow_id", "run_id"):
        expect(isinstance(body.get(key), str) and body[key] != "", f"POST /orders lacks {key}: {body}")
    expect(body["workflow_id"] == f"order-{body['order_id']}", f"workflow ID is not order-<order_id>: {body}")
    return body["order_id"]


def view(base: str, order_id: str, app: str) -> dict[str, Any]:
    status, body = request(base, "GET", f"/orders/{order_id}")
    expect(status == 200, f"GET /orders/{order_id} returned {status}: {body}")
    expect(isinstance(body, dict), f"GET /orders/{order_id} did not return JSON: {body}")
    expect(body.get("order_id") == order_id, f"order view has the wrong order_id: {body}")
    expect(body.get("stage") in STAGES, f"order view has an unknown stage: {body}")
    expect(body.get("app") == app, f"order view app is {body.get('app')!r}, expected {app!r}")
    for key in ("reservation_id", "payment_id"):
        expect(key in body and (body[key] is None or isinstance(body[key], str)), f"order view lacks {key}: {body}")
    return body


def wait_for(base: str, order_id: str, app: str, stages: set[str], seconds: float) -> dict[str, Any]:
    deadline = time.monotonic() + seconds
    current: dict[str, Any] = {}
    while time.monotonic() < deadline:
        current = view(base, order_id, app)
        if current["stage"] in stages:
            return current
        expect(current["stage"] not in FINAL, f"order {order_id} closed as {current['stage']}, expected {sorted(stages)}")
        time.sleep(0.5)
    raise Failure(f"order {order_id} stayed {current.get('stage')!r}, expected {sorted(stages)} within {seconds:.0f}s")


def expect_steps(order_id: str, *expected: str) -> None:
    """The order's activities that finished, in their order, as its history has them."""
    server = os.environ.get("DURABLE_WORKFLOW_SERVER_URL", "http://localhost:8080").rstrip("/")

    def read(*path: str) -> Any:
        url = "/".join([server, "api", *(urllib.parse.quote(part, safe="") for part in path)])
        req = urllib.request.Request(url, headers={
            "Accept": JSON,
            "Authorization": "Bearer " + os.environ.get("DURABLE_WORKFLOW_AUTH_TOKEN", "dev-token"),
            "X-Namespace": os.environ.get("DURABLE_WORKFLOW_NAMESPACE", "default"),
            "X-Durable-Workflow-Control-Plane-Version": "2",
        })
        with urllib.request.urlopen(req, timeout=30) as response:
            return json.load(response)

    workflow = f"order-{order_id}"
    run = read("workflows", workflow)["run_id"]
    if not re.fullmatch(r"[0-9A-Z]{26}", run):
        raise Failure(f"{workflow} has the run ID {run!r}")
    events = read("workflows", workflow, "runs", run, "history")["events"]
    steps = [event["payload"]["activity_type"] for event in events if event["event_type"] == "ActivityCompleted"]
    expect(steps == list(expected), f"order {order_id} finished the steps {steps}, expected {list(expected)}")


def decide(base: str, order_id: str, approved: bool) -> None:
    status, body = request(base, "POST", f"/orders/{order_id}/approval", {"approved": approved})
    expect(status == 202, f"approval returned {status}: {body}")
    expect(body == {"order_id": order_id, "approved": approved}, f"approval body is {body}")


def wait_until_closed(base: str, order_id: str) -> None:
    """Wait until the order refuses an approval, so its run has closed."""
    deadline = time.monotonic() + 30
    status, body = 0, None
    while time.monotonic() < deadline:
        status, body = request(base, "POST", f"/orders/{order_id}/approval", {"approved": True})
        if status == 409:
            return
        expect(status == 202, f"approving the cancelled order {order_id} returned {status}: {body}")
        time.sleep(0.5)
    raise Failure(f"order {order_id} was still open 30s after it was cancelled: {status} {body}")


def run(base: str, app: str, approval_timeout: float) -> None:
    wait_until_ready(base, 300)
    status, page = request(base, "GET", "/")
    expect(status == 200 and isinstance(page, str) and "<" in page, f"GET / did not return HTML ({status})")

    small = place(base, 2500)
    done = wait_for(base, small, app, {"completed"}, 60)
    expect(done["reservation_id"] and done["payment_id"], f"a small order completes with both IDs: {done}")
    expect_steps(small, RESERVE, CHARGE)
    print(f"small order completed: {small}")

    approved = place(base, 25000)
    wait_for(base, approved, app, {"awaiting_approval"}, 60)
    decide(base, approved, True)
    done = wait_for(base, approved, app, {"completed"}, 60)
    expect(done["reservation_id"] and done["payment_id"], f"an approved order completes with both IDs: {done}")
    expect_steps(approved, RESERVE, CHARGE)
    print(f"approved order completed: {approved}")

    rejected = place(base, 25000)
    wait_for(base, rejected, app, {"awaiting_approval"}, 60)
    decide(base, rejected, False)
    done = wait_for(base, rejected, app, {"rejected"}, 60)
    expect(done["reservation_id"] and done["payment_id"] is None, f"a rejected order is not charged: {done}")
    expect_steps(rejected, RESERVE, RELEASE)
    print(f"rejected order released: {rejected}")

    expired = place(base, 25000)
    wait_for(base, expired, app, {"awaiting_approval"}, 60)
    done = wait_for(base, expired, app, {"expired"}, approval_timeout + 60)
    expect(done["payment_id"] is None, f"an expired order is not charged: {done}")
    expect_steps(expired, RESERVE, RELEASE)
    print(f"unapproved order expired: {expired}")

    declined = place(base, 2500, item="declined")
    done = wait_for(base, declined, app, {"payment_failed"}, 60)
    expect(done["reservation_id"] and done["payment_id"] is None, f"a declined order has no payment: {done}")
    expect_steps(declined, RESERVE, RELEASE)
    print(f"declined order released: {declined}")

    cancelled = place(base, 25000)
    wait_for(base, cancelled, app, {"awaiting_approval"}, 60)
    status, body = request(base, "POST", f"/orders/{cancelled}/cancellation")
    expect(status == 202 and body == {"order_id": cancelled}, f"cancellation returned {status}: {body}")
    done = wait_for(base, cancelled, app, {"cancelled"}, 60)
    expect(done["reservation_id"] and done["payment_id"] is None, f"a cancelled order is not charged: {done}")
    wait_until_closed(base, cancelled)
    done = view(base, cancelled, app)
    expect(done["stage"] == "cancelled", f"the view of a cancelled order changed when it closed: {done}")
    expect_steps(cancelled, RESERVE, RELEASE)
    print(f"cancelled order released: {cancelled}")

    for method, path, body in (
        ("GET", "/orders/does-not-exist", None),
        ("POST", "/orders/does-not-exist/cancellation", None),
        ("POST", "/orders/does-not-exist/approval", {"approved": True}),
    ):
        status, _ = request(base, method, path, body)
        expect(status == 404, f"{method} {path} returned {status}, expected 404")
    status, _ = request(base, "POST", "/orders", {"item": "", "quantity": 0, "amount_cents": -1})
    expect(status == 422, f"invalid order input returned {status}, expected 422")

    path = f"/orders/{expired}/approval"
    status, body = request(base, "POST", path, {"approved": True})
    expect(status == 409, f"approving a closed order returned {status}, expected 409: {body}")
    status, body = request(base, "POST", f"/orders/{expired}/cancellation")
    expect(status == 409, f"cancelling a closed order returned {status}, expected 409: {body}")
    for undecided in ({}, {"approved": None}):
        status, _ = request(base, "POST", path, undecided)
        expect(status == 422, f"the approval {undecided} returned {status}, expected 422")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("base_url")
    parser.add_argument("--app", required=True, help="the app's directory name under apps/")
    parser.add_argument("--approval-timeout", type=float, required=True)
    arguments = parser.parse_args()
    try:
        run(arguments.base_url.rstrip("/"), arguments.app, arguments.approval_timeout)
    except Failure as failure:
        print(f"FAIL {arguments.app}: {failure}", file=sys.stderr)
        return 1
    print(f"PASS {arguments.app}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
