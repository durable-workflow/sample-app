# php-laravel

A standard [Laravel](https://laravel.com) 13 app that runs its order workflow
on a Durable Workflow Server. It uses the PHP SDK,
[`durable-workflow/sdk`](https://github.com/durable-workflow/sdk-php), in
service mode: the SDK's Laravel bridge gives the app a workflow client and an
Artisan worker command. The app has no database; each order's state lives in
its workflow.

## Run it

From the repository root:

```bash
scripts/dev php-laravel        # the Server, then the app on http://localhost:8003
scripts/dev test php-laravel   # run the shared order scenario against it
```

`bin/dev` runs `composer install`, creates `.env` from `.env.example`, then
starts `php artisan serve` and `php artisan durable-workflow:work` together.
It needs PHP 8.3 or newer with the `pcntl` extension, and Composer 2.

## Read these first

| File | What it shows |
| --- | --- |
| [`app/Workflows/OrderApprovalWorkflow.php`](app/Workflows/OrderApprovalWorkflow.php) | The workflow: reserve, wait for the `approval` signal with a durable timeout, then charge or release. A saga releases the inventory of a declined or cancelled order. Also the `status` query. |
| [`app/Activities/OrderActivities.php`](app/Activities/OrderActivities.php) | The activities the worker runs. |
| [`app/Http/Controllers/OrderController.php`](app/Http/Controllers/OrderController.php) | Starts a workflow, queries or reads its result, sends the approval signal, and asks for a cancellation. |
| [`config/durable-workflow.php`](config/durable-workflow.php) | The bridge's settings and the handler classes the worker registers. |
| [`routes/api.php`](routes/api.php), [`bootstrap/app.php`](bootstrap/app.php) | The JSON routes, and the 404 for an unknown order. |

## Use your own Server

Set these in the environment or in `.env`:

| Variable | Default |
| --- | --- |
| `DURABLE_WORKFLOW_SERVER_URL` | `http://localhost:8080` |
| `DURABLE_WORKFLOW_AUTH_TOKEN` | `dev-token` |
| `DURABLE_WORKFLOW_NAMESPACE` | `default` |
| `DURABLE_WORKFLOW_TASK_QUEUE` | `orders-php-laravel` |
| `ORDER_APPROVAL_TIMEOUT_SECONDS` | `300` |
| `PORT` | `8003` |

The SDK's Laravel bridge reads these names itself, in both the web server and
the worker. In production, run the web app and the worker as separate
processes, each with its own token: `DURABLE_WORKFLOW_CLIENT_TOKEN` and
`DURABLE_WORKFLOW_WORKER_TOKEN` override `DURABLE_WORKFLOW_AUTH_TOKEN` for the
web app and the worker.
