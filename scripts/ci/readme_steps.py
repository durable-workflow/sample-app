"""Throwaway: the steps in README.md. Stop an app while orders wait, start it again, go on."""
import json, os, pathlib, signal, sqlite3, subprocess, sys, time, urllib.error, urllib.request
root = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root / "apps"))
import e2e

app, base = sys.argv[1], f"http://localhost:{sys.argv[2]}"
os.environ["ORDER_APPROVAL_TIMEOUT_SECONDS"] = "300"
SERVER = "http://localhost:8080/api"


def server(method, path, body=None):
    request = urllib.request.Request(SERVER + path, method=method, data=None if body is None else json.dumps(body).encode(), headers={
        "Accept": "application/json", "Content-Type": "application/json", "Authorization": "Bearer dev-token",
        "X-Namespace": "default", "X-Durable-Workflow-Control-Plane-Version": "2"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode()


def start():
    process = subprocess.Popen([str(root / "scripts/dev"), app], start_new_session=True)
    e2e.wait_until_ready(base, 600)
    return process


def stop(process):
    began = time.monotonic()
    os.killpg(process.pid, signal.SIGINT)  # what Ctrl+C sends
    try:
        code = process.wait(60)
    finally:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    print(f"stopped after {time.monotonic() - began:.1f}s with exit code {code}", flush=True)
    try:
        e2e.request(base, "GET", "/healthz")
        raise e2e.Failure("the app still answers after Ctrl+C")
    except OSError:
        pass


problems = []
process = start()
approve, cancel = e2e.place(base, 25000), e2e.place(base, 25000)
before = {order: e2e.wait_for(base, order, app, {"awaiting_approval"}, 60) for order in (approve, cancel)}
stop(process)
print("cancel while the app is down:", server("POST", f"/workflows/order-{cancel}/cancel", {"reason": "customer changed their mind"}), flush=True)
early = "never-taken"
print("start while the app is down:", server("POST", "/workflows", {"workflow_id": f"order-{early}", "workflow_type": "orders.approval",
    "task_queue": f"orders-{app}", "input": [{"order_id": early, "item": "lamp", "quantity": 1, "amount_cents": 25000, "approval_timeout_seconds": 300}]}), flush=True)
table = pathlib.Path(e2e.__file__).parent / app / "storage/database.sqlite"
if table.exists():  # this app looks up the workflow in its own table
    with sqlite3.connect(table) as database:
        columns = [row[1] for row in database.execute("PRAGMA table_info(orders)")]
        values = ", ".join({"id": f"'{early}'", "workflow_id": f"'order-{early}'"}.get(c, c) for c in columns)
        database.execute(f"INSERT INTO orders ({', '.join(columns)}) SELECT {values} FROM orders WHERE id = ?", (approve,))
print("cancel it before a worker took it:", server("POST", f"/workflows/order-{early}/cancel", {}), flush=True)
process = start()
try:
    now = e2e.view(base, approve, app)
    e2e.expect(now == before[approve], f"the waiting order changed: {before[approve]} -> {now}")
    e2e.decide(base, approve, True)
    done = e2e.wait_for(base, approve, app, {"completed"}, 60)
    e2e.expect(done["reservation_id"] == before[approve]["reservation_id"], f"reserved again: {done}")
    e2e.expect_steps(approve, e2e.RESERVE, e2e.CHARGE)
    print("PASS approved after a restart", flush=True)
    e2e.wait_until_closed(base, cancel)
    done = e2e.wait_for(base, cancel, app, {"cancelled"}, 60)
    e2e.expect(done["reservation_id"] == before[cancel]["reservation_id"], f"lost the reservation: {done}")
    e2e.expect_steps(cancel, e2e.RESERVE, e2e.RELEASE)
    described = server("GET", f"/workflows/order-{cancel}")[1]
    print("PASS cancelled while the app was down:", {key: described.get(key) for key in ("status", "closed_reason", "stop_reason")}, flush=True)
    answer = e2e.request(base, "GET", f"/orders/{early}")
    print("view of an order cancelled before a worker took it:", answer, flush=True)
    e2e.expect(answer[0] == 200 and answer[1]["stage"] == "cancelled", "that order isn't shown as cancelled")
    print("PASS cancelled before a worker took it", flush=True)
except e2e.Failure as failure:
    problems.append(str(failure)); print("FAIL", app, failure, flush=True)
finally:
    stop(process)
sys.exit(bool(problems))
