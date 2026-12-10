<?php

// The durable-workflow/sdk Laravel bridge reads this file. Credentials stay in
// the process environment: the web app uses DURABLE_WORKFLOW_CLIENT_TOKEN and
// the worker DURABLE_WORKFLOW_WORKER_TOKEN (bin/dev sets both).

return [
    'runtime_url' => env('DURABLE_WORKFLOW_SERVER_URL', 'http://localhost:8080'),
    'namespace' => env('DURABLE_WORKFLOW_NAMESPACE', 'default'),
    'task_queue' => env('DURABLE_WORKFLOW_TASK_QUEUE', 'orders-php-laravel'),

    // The classes the worker registers, listed so no discovery cache is needed.
    'discover' => [],
    'handlers' => [
        App\Workflows\OrderApprovalWorkflow::class,
        App\Activities\OrderActivities::class,
    ],

    'poll_timeout_seconds' => env('DURABLE_WORKFLOW_POLL_TIMEOUT_SECONDS', 5),
];
