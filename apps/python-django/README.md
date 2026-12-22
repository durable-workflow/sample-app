# python-django

A [Django](https://www.djangoproject.com) 5.2 project that runs the shared
order-approval scenario with the Durable Workflow Python SDK,
[`durable-workflow`](https://pypi.org/project/durable-workflow/) 2.57.0.
Django serves the page and the JSON endpoints; a management command runs the
worker. Orders live in their workflows, so there is no database.

## Run it

You need Python 3.10 or later and Docker. From the repository root:

```bash
scripts/dev python-django       # the Server, then the app on http://localhost:8004
scripts/dev test python-django  # the end-to-end scenario
```

`bin/dev` creates `.venv`, installs the hash-pinned `requirements.txt`, then
runs `manage.py runserver` and `manage.py run_worker` together.

## What to read first

1. [`orders/workflows.py`](orders/workflows.py): the `orders.approval`
   workflow, its `approval` signal, its `status` query and the approval
   window, a condition wait with a durable timeout. A saga releases the
   inventory of a declined or cancelled order.
2. [`orders/activities.py`](orders/activities.py): reserve, charge and release.
3. [`orders/views.py`](orders/views.py): `place_order` starts the workflow,
   `order_detail` queries it or reads its result, `decide_approval` signals
   it, and `cancel_order` asks it to cancel.
4. [`orders/management/commands/run_worker.py`](orders/management/commands/run_worker.py):
   the worker process.

## Use your own Server

Settings come from the environment. `Client.from_env()` in
[`orders/client.py`](orders/client.py) reads the Server URL, token and
namespace, and [`shop/settings.py`](shop/settings.py) the task queue:

```bash
export DURABLE_WORKFLOW_SERVER_URL=https://workflows.example.com
export DURABLE_WORKFLOW_AUTH_TOKEN=...
export DURABLE_WORKFLOW_NAMESPACE=default
export DURABLE_WORKFLOW_TASK_QUEUE=orders-python-django
export ORDER_APPROVAL_TIMEOUT_SECONDS=300
apps/python-django/bin/dev
```

The SDK also reads separate `DURABLE_WORKFLOW_CLIENT_TOKEN` and
`DURABLE_WORKFLOW_WORKER_TOKEN`, which override the shared token for client
requests and for the worker's task polling. `bin/dev` defaults the Server URL
and token to the local Server's; `manage.py` on its own uses only what the
environment sets.

For production, serve `shop.wsgi` or `shop.asgi` with your usual server, set
`DJANGO_SECRET_KEY`, `DJANGO_DEBUG=false` and `DJANGO_ALLOWED_HOSTS`, and run
`python manage.py run_worker` as its own long-lived process.

To change dependencies, edit `requirements.in` and run
`uv pip compile requirements.in --universal --python-version 3.10 --generate-hashes -o requirements.txt`.
