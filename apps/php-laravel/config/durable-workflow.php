<?php

// The durable-workflow/sdk Laravel bridge reads this file. Credentials stay in
// the environment: the web app and the worker both read DURABLE_WORKFLOW_AUTH_TOKEN,
// and DURABLE_WORKFLOW_CLIENT_TOKEN or DURABLE_WORKFLOW_WORKER_TOKEN overrides it
// for one of them.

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

    // Delivers a cancellation request to the workflow, so it can clean up.
    'worker' => [
        'cooperative_cancellation' => true,
    ],

    'poll_timeout_seconds' => env('DURABLE_WORKFLOW_POLL_TIMEOUT_SECONDS', 5),
];
