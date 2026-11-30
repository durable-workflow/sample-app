<?php

declare(strict_types=1);

use Composer\InstalledVersions;
use DurableWorkflow\Client;
use DurableWorkflow\Codec\AvroBinaryValue;
use DurableWorkflow\Codec\AvroPayloadCodec;
use DurableWorkflow\Codec\PayloadCodec;
use DurableWorkflow\Exception\ActivityFailed;
use DurableWorkflow\Exception\CodecException;
use DurableWorkflow\Exception\ServerException;
use DurableWorkflow\Worker;
use DurableWorkflow\Worker\PollResponse;
use DurableWorkflow\Worker\QueryContext;
use DurableWorkflow\Worker\Replayer;
use DurableWorkflow\Worker\WorkflowCommand;
use DurableWorkflow\Worker\WorkflowContext;

if (! class_exists(Client::class)) {
    require __DIR__.'/vendor/autoload.php';
}

require __DIR__.'/child_workflows.php';
require_once __DIR__.'/timer_upgrades.php';

const WORKFLOW_TYPES = [
    'sample-app.child-matrix.php.child',
    'sample-app.child-matrix.php.parent-php',
    'sample-app.child-matrix.php.parent-python',
    'sample-app.child-matrix.php.parent-rust',
    'polyglot.php.greeter',
    'polyglot.php.timer',
    'polyglot.php.concurrent-timers',
    'polyglot.php.upgrade-timer',
    'polyglot.php.upgrade-concurrent-timers',
    'polyglot.php.updates',
    'polyglot.PolyglotWorkflow',
    'polyglot.php-to-python.greeter',
    'polyglot.php-to-python.type-roundtrip',
    'polyglot.php-to-python.binary-type-roundtrip',
    'polyglot.php-to-python.typed-error',
    'polyglot.php-to-rust.greeter',
    'polyglot.php-to-rust.type-roundtrip',
    'polyglot.php-to-rust.binary-type-roundtrip',
    'polyglot.php.signal-query',
];

const ACTIVITY_TYPES = [
    'polyglot.php.marker',
    'polyglot.php.describe',
    'polyglot.python-to-php.marker',
    'polyglot.python-to-php.describe',
    'polyglot.python-to-php.echo',
    'polyglot.python-to-php.binary-echo',
    'polyglot.rust-to-php.echo',
    'polyglot.rust-to-php.binary-echo',
    'polyglot.python-to-php.typed-error',
];

/** @return array<string, string|false> */
function commandOptions(): array
{
    $options = getopt('', [
        'mode::',
        'server-url::',
        'token::',
        'namespace::',
        'task-queue::',
        'worker-id::',
        'poll-timeout::',
    ]);

    return is_array($options) ? $options : [];
}

/** @param array<string, string|false> $options */
function option(array $options, string $name, string $default): string
{
    $value = $options[$name] ?? null;

    return is_string($value) && $value !== '' ? $value : $default;
}

/** @return list<mixed> */
function decodeArguments(PayloadCodec $codec, mixed $raw): array
{
    if ($raw === null || $raw === '') {
        return [];
    }

    $decoded = (is_array($raw) || is_string($raw)) ? $codec->decodeEnvelope($raw) : $raw;

    return is_array($decoded) && array_is_list($decoded) ? $decoded : [$decoded];
}

/** @param array<string, mixed> $task */
function assertAvroTaskPayloadCodec(array $task): void
{
    $codec = $task['payload_codec'] ?? null;
    if ($codec === 'avro') {
        return;
    }

    $rendered = ! array_key_exists('payload_codec', $task)
        ? 'missing'
        : (is_string($codec) ? sprintf('"%s"', $codec) : get_debug_type($codec));

    throw new CodecException(sprintf(
        'unsupported_payload_codec: worker task payload_codec %s is not supported by Durable Workflow 2.0; use payload_codec="avro" with the fixed Avro Value schema and single-object framing. JSON remains the HTTP document transport, not a workflow payload codec.',
        $rendered,
    ));
}

function normalizeSignalValue(mixed $value): mixed
{
    if (is_array($value) && array_is_list($value) && count($value) === 1) {
        return $value[0];
    }

    return $value;
}

/** @return list<mixed> */
function signalValues(QueryContext $context, PayloadCodec $codec, string $signalName): array
{
    $history = $context->history;
    if ($history === []) {
        $export = $context->task['history_export'] ?? null;
        $history = is_array($export) && is_array($export['history_events'] ?? null)
            ? array_values($export['history_events'])
            : [];
    }

    $signals = [];
    foreach ($history as $event) {
        if (($event['event_type'] ?? $event['type'] ?? null) !== 'SignalReceived') {
            continue;
        }
        $payload = is_array($event['payload'] ?? null) ? $event['payload'] : [];
        if (($payload['signal_name'] ?? null) !== $signalName) {
            continue;
        }
        $raw = $payload['arguments'] ?? $payload['value'] ?? $payload['input'] ?? null;
        $signals[] = normalizeSignalValue(decodeArguments($codec, $raw));
    }

    return $signals;
}

/** @return array<string, mixed> */
function queryWorkflowInput(QueryContext $context, PayloadCodec $codec): array
{
    $raw = $context->task['workflow_arguments'] ?? $context->task['arguments'] ?? null;
    $arguments = decodeArguments($codec, $raw);

    return is_array($arguments[0] ?? null) ? $arguments[0] : [];
}

function decodeFailureDetails(PayloadCodec $codec, mixed $details, string $detailsCodec = ''): mixed
{
    if (is_string($details) && $detailsCodec === 'avro') {
        return $codec->decode($details);
    }
    if (is_array($details) && isset($details['codec'], $details['blob'])) {
        return $codec->decodeEnvelope($details);
    }
    if (is_array($details) && isset($details['payload'])) {
        return decodeFailureDetails($codec, $details['payload'], $detailsCodec);
    }
    if (is_array($details) && array_is_list($details) && count($details) === 1) {
        return decodeFailureDetails($codec, $details[0], $detailsCodec);
    }

    return $details;
}

/** @return array<string, mixed> */
function failureResult(ActivityFailed $failure, PayloadCodec $codec): array
{
    $payload = $failure->failure ?? [];
    $exception = is_array($payload['exception'] ?? null) ? $payload['exception'] : [];
    $details = $exception['details'] ?? $payload['details'] ?? null;
    $detailsCodec = (string) ($exception['details_payload_codec'] ?? $payload['details_payload_codec'] ?? '');

    try {
        $details = decodeFailureDetails($codec, $details, $detailsCodec);
    } catch (Throwable) {
        // Preserve the raw public failure fields if an older server used a
        // details representation that the current codec cannot unwrap.
    }

    return [
        'message' => $failure->getMessage(),
        'activity_type' => $failure->activityType,
        'exception_type' => $failure->failureType
            ?? (is_string($exception['type'] ?? null) ? $exception['type'] : null),
        'non_retryable' => $failure->nonRetryable,
        'details' => $details,
    ];
}

/** @return array<string, mixed> */
function runtimeMarker(string $activityType, array $request): array
{
    $name = (string) ($request['name'] ?? '');

    return [
        'runtime' => 'php',
        'activity' => $activityType,
        'marker' => 'php-activity-worker',
        'name' => $name,
        'locale' => (string) ($request['locale'] ?? 'en'),
        'message' => sprintf('php handled %s', $name),
    ];
}

/** @return array<string, mixed> */
function describeRuntime(string $activityType, array $marker): array
{
    $runtime = (string) ($marker['runtime'] ?? 'unknown');

    return [
        'runtime' => 'php',
        'activity' => $activityType,
        'marker_runtime' => $runtime,
        'summary' => sprintf('%s activity marker returned for %s', $runtime, (string) ($marker['name'] ?? '')),
    ];
}

/** @return array<string, mixed> */
function echoValue(array $value): array
{
    return [
        'runtime' => 'php',
        'value' => $value,
        'codec' => [
            'codec' => 'avro',
            'implementation' => 'Apache Avro',
            'package' => 'apache/avro',
            'version' => InstalledVersions::getPrettyVersion('apache/avro')
                ?? InstalledVersions::getVersion('apache/avro'),
            'schema' => 'durable_workflow.protocol.Value',
            'fingerprint' => AvroPayloadCodec::VALUE_SCHEMA_FINGERPRINT_HEX,
            'framing' => 'single_object',
        ],
    ];
}

/** @param array<string, mixed> $value */
function echoNativeBinaryValue(array $value): array
{
    $binaryEvidence = nativeBinaryEvidence($value, 'php');
    $result = echoValue($value);
    $result['binary_evidence'] = $binaryEvidence;

    return $result;
}

/**
 * @param  array<string, mixed>  $payload
 * @return array<string, mixed>
 */
function nativeBinaryPayload(array $payload): array
{
    $encoded = $payload['binary_base64'] ?? null;
    $text = $payload['binary_text'] ?? null;
    if (! is_string($encoded) || ! is_string($text)) {
        throw new InvalidArgumentException('binary_base64 and binary_text must be strings.');
    }

    $bytes = base64_decode($encoded, true);
    if ($bytes === false) {
        throw new InvalidArgumentException('binary_base64 must contain strict base64.');
    }
    if ($bytes === $text) {
        throw new InvalidArgumentException('Binary fixture must be distinct from its UTF-8 text companion.');
    }

    $payload['binary_native'] = AvroBinaryValue::fromBytes($bytes);

    return $payload;
}

/**
 * @param  array<string, mixed>  $value
 * @return array<string, mixed>
 */
function nativeBinaryEvidence(array $value, string $runtime): array
{
    $binary = $value['binary_native'] ?? null;
    $text = $value['binary_text'] ?? null;
    $encoded = $value['binary_base64'] ?? null;
    if (! $binary instanceof AvroBinaryValue) {
        throw new UnexpectedValueException(sprintf(
            'Expected native PHP AvroBinaryValue, received %s.',
            get_debug_type($binary),
        ));
    }
    if (! is_string($text) || ! is_string($encoded)) {
        throw new UnexpectedValueException('Expected binary text and base64 fixtures as strings.');
    }

    $expected = base64_decode($encoded, true);
    if ($expected === false || $binary->bytes !== $expected) {
        throw new UnexpectedValueException('Native PHP bytes changed across the worker boundary.');
    }
    if ($binary->bytes === $text) {
        throw new UnexpectedValueException('Native PHP bytes collapsed into the UTF-8 text value.');
    }

    return [
        'runtime' => $runtime,
        'native_type' => 'AvroBinaryValue',
        'base64' => base64_encode($binary->bytes),
        'byte_length' => strlen($binary->bytes),
        'matches_expected' => true,
        'text_type' => 'string',
        'text_value' => $text,
        'text_and_bytes_distinct' => true,
    ];
}

/**
 * @param  array<string, mixed>  $payload
 * @return array{echo: array<string, mixed>, binary_evidence: array<string, mixed>}
 */
function completeNativeBinaryRoundtrip(array $payload, mixed $echo): array
{
    if (! is_array($echo) || ! is_array($echo['value'] ?? null)) {
        throw new UnexpectedValueException('Activity did not return the native binary payload.');
    }

    $workflowEvidence = nativeBinaryEvidence($echo['value'], 'php');
    $activityEvidence = is_array($echo['binary_evidence'] ?? null)
        ? $echo['binary_evidence']
        : nativeBinaryEvidence($echo['value'], (string) ($echo['runtime'] ?? 'unknown'));
    $echo['value'] = $payload;
    $echo['binary_evidence'] = $activityEvidence;

    return [
        'echo' => $echo,
        'binary_evidence' => [
            'activity' => $activityEvidence,
            'workflow' => $workflowEvidence,
        ],
    ];
}

function typeRoundtripWorkflow(string $activityType): Closure
{
    return static function (WorkflowContext $context, array $payload) use ($activityType): array {
        $echo = $context->activity($activityType, [nativeBinaryPayload($payload)]);
        $roundtrip = completeNativeBinaryRoundtrip($payload, $echo);

        return [
            'workflow_runtime' => 'php',
            'activity_runtime' => is_array($echo) ? ($echo['runtime'] ?? null) : null,
            'input' => $payload,
            'echo' => $roundtrip['echo'],
            'binary_evidence' => $roundtrip['binary_evidence'],
        ];
    };
}

function polyglotWorkflow(string $workflowQueue, string $pythonQueue, string $rustQueue): Closure
{
    return static function (WorkflowContext $context, array $request) use ($workflowQueue, $pythonQueue, $rustQueue): array {
        $name = (string) ($request['name'] ?? 'Ada');
        $items = is_array($request['items'] ?? null) ? $request['items'] : [
            ['quantity' => 2, 'unit_price_cents' => 1500],
            ['quantity' => 1, 'unit_price_cents' => 4200],
        ];

        $calculation = $context->activity(
            'polyglot.php-to-python.tally',
            [$items],
            ['queue' => $pythonQueue],
        );
        $receipt = $context->activity(
            'polyglot.php-to-rust.receipt',
            [[
                'name' => $name,
                'item_count' => is_array($calculation) ? ($calculation['item_count'] ?? null) : null,
                'total_cents' => is_array($calculation) ? ($calculation['total_cents'] ?? null) : null,
                'calculation_runtime' => is_array($calculation) ? ($calculation['runtime'] ?? null) : null,
            ]],
            ['queue' => $rustQueue],
        );

        return [
            'workflow' => 'PolyglotWorkflow',
            'workflow_runtime' => 'php',
            'activity_runtimes' => [
                'calculation' => is_array($calculation) ? ($calculation['runtime'] ?? null) : null,
                'receipt' => is_array($receipt) ? ($receipt['runtime'] ?? null) : null,
            ],
            'task_queues' => [
                'workflow' => $workflowQueue,
                'python_activity' => $pythonQueue,
                'rust_activity' => $rustQueue,
            ],
            'request' => [
                'name' => $name,
                'items' => $items,
            ],
            'python_calculation' => $calculation,
            'rust_receipt' => $receipt,
            'summary' => sprintf(
                'PHP orchestrated a Python order calculation and a Rust receipt: %s',
                is_array($receipt) ? (string) ($receipt['message'] ?? 'receipt unavailable') : 'receipt unavailable',
            ),
        ];
    };
}

function phpToPythonWorkflow(): Closure
{
    return static function (WorkflowContext $context, string $value): array {
        $reverse = $context->activity('polyglot.php-to-python.reverse', [$value]);
        $tally = $context->activity('polyglot.php-to-python.tally', [[
            ['quantity' => 2, 'unit_price_cents' => 1500],
            ['quantity' => 1, 'unit_price_cents' => 4200],
        ]]);

        return [
            'workflow_runtime' => 'php',
            'activity_runtime' => is_array($reverse) ? ($reverse['runtime'] ?? null) : null,
            'input' => $value,
            'reverse' => $reverse,
            'tally' => $tally,
        ];
    };
}

function signalQueryWorkflow(): Closure
{
    return static function (WorkflowContext $context, array $request): ?array {
        $conditionKey = 'polyglot.signal.polyglot-signal';
        Fiber::suspend(WorkflowCommand::conditionWait(
            static fn (): bool => count($context->signals('polyglot-signal')) >= 2,
            $conditionKey,
            hash('sha256', $conditionKey),
            null,
        ));

        $deliveries = $context->signals('polyglot-signal');

        return [
            'workflow_runtime' => 'php',
            'request' => $request,
            'signal' => normalizeSignalValue($deliveries[0]),
        ];
    };
}

/** @param list<list<mixed>> $increments */
function incrementState(array $increments): array
{
    $counter = 0;
    $mutations = [];
    foreach ($increments as [$request]) {
        if (! is_array($request) || ! is_int($request['delta'] ?? null) || ! is_string($request['request_id'] ?? null)) {
            throw new InvalidArgumentException('An increment needs an integer delta and request identity.');
        }
        $counter += $request['delta'];
        $mutations[] = $request['request_id'];
    }

    return ['counter' => $counter, 'mutations' => $mutations];
}

function appliedIncrementState(QueryContext $context, PayloadCodec $codec): array
{
    $increments = [];
    $seen = [];
    foreach ($context->events('UpdateApplied') as $event) {
        $payload = $event['payload'];
        if (($payload['update_name'] ?? null) !== 'increment' || isset($seen[$payload['update_id']])) {
            continue;
        }
        $seen[$payload['update_id']] = true;
        $increments[] = decodeArguments($codec, $payload['arguments']);
    }

    return incrementState($increments);
}

function configureWorkflows(Worker $worker, PayloadCodec $codec): void
{
    configureChildWorkflows($worker);
    $worker->registerWorkflow('polyglot.php.updates', static function (WorkflowContext $context, string $request): array {
        $context->waitCondition(static fn (): bool => $context->signals('updates-finish') !== [], 'updates-finish');

        return ['workflow_runtime' => 'php', 'request' => $request,
            'state' => incrementState($context->updates('increment'))];
    });
    $worker->declareSignal('polyglot.php.updates', 'updates-finish', static fn (): mixed => null);
    $echo = static function (QueryContext $context, array $request): array {
        if (getenv('POLYGLOT_UPDATE_VALIDATORS') === '1' && $request['value'] === 'goodbye') {
            fwrite(STDERR, "Rejected update reached echo handler\n");
        }

        return ['handler_runtime' => 'php', 'request' => $request];
    };
    $worker->registerUpdate('polyglot.php.updates', 'echo', $echo);
    if (getenv('POLYGLOT_UPDATE_VALIDATORS') === '1') {
        $worker->registerUpdate('polyglot.php.updates', 'validated-echo', $echo);
        $worker->registerUpdateValidator('polyglot.php.updates', 'validated-echo', static function (QueryContext $context, array $request): void {
            if ($request['value'] !== 'hello') {
                throw new DomainException('The PHP echo validator requires hello.');
            }
            fwrite(STDERR, 'Echo validator approved '.$request['request_id'].PHP_EOL);
        });
    }
    $worker->registerUpdate('polyglot.php.updates', 'increment', static function (QueryContext $context, array $request) use ($codec): array {
        $state = appliedIncrementState($context, $codec);
        $state['counter'] += $request['delta'];
        $state['mutations'][] = $request['request_id'];

        return ['handler_runtime' => 'php', 'request' => $request, 'state' => $state];
    });
    $worker->registerQuery('polyglot.php.updates', 'counter', static fn (QueryContext $context): array => appliedIncrementState($context, $codec));

    $worker->registerWorkflow('polyglot.php.timer', static function (WorkflowContext $context, string $request): array {
        $context->sleep(30);

        return ['workflow_runtime' => 'php', 'request' => $request, 'timer_seconds' => 30];
    });

    $worker->registerWorkflow('polyglot.php.concurrent-timers', static function (WorkflowContext $context, string $request): array {
        $context->all([
            $context->deferTimer(60),
            $context->deferTimer(30),
            $context->deferTimer(45),
        ]);

        return ['workflow_runtime' => 'php', 'request' => $request, 'timer_seconds' => [60, 30, 45]];
    });

    registerTimerUpgradeApplications($worker, getenv('POLYGLOT_TIMER_APPLICATION') ?: 'v2');

    $workflowQueue = getenv('POLYGLOT_WORKFLOW_TASK_QUEUE') ?: 'polyglot-workflow';
    $pythonQueue = getenv('POLYGLOT_PHP2PY_TASK_QUEUE') ?: 'polyglot-php-to-python';
    $rustQueue = getenv('POLYGLOT_TO_RUST_TASK_QUEUE') ?: 'polyglot-to-rust';

    $worker->registerWorkflow(
        'polyglot.PolyglotWorkflow',
        polyglotWorkflow($workflowQueue, $pythonQueue, $rustQueue),
    );

    $worker->registerWorkflow(
        'polyglot.php.greeter',
        static function (WorkflowContext $context, array $request): array {
            $marker = $context->activity('polyglot.php.marker', [$request]);
            $description = $context->activity('polyglot.php.describe', [$marker]);

            return [
                'workflow_runtime' => 'php',
                'activity_runtime' => is_array($marker) ? ($marker['runtime'] ?? null) : null,
                'request' => $request,
                'php_marker' => $marker,
                'php_description' => $description,
            ];
        },
    );

    $worker->registerWorkflow('polyglot.php-to-python.greeter', phpToPythonWorkflow());

    $worker->registerWorkflow(
        'polyglot.php-to-python.type-roundtrip',
        typeRoundtripWorkflow('polyglot.php-to-python.echo'),
    );

    $worker->registerWorkflow(
        'polyglot.php-to-python.binary-type-roundtrip',
        typeRoundtripWorkflow('polyglot.php-to-python.binary-echo'),
    );

    $worker->registerWorkflow(
        'polyglot.php-to-python.typed-error',
        static function (WorkflowContext $context, array $request) use ($codec): array {
            try {
                $context->activity('polyglot.php-to-python.typed-error', [$request]);
            } catch (ActivityFailed $failure) {
                return [
                    'workflow_runtime' => 'php',
                    'activity_runtime' => 'python',
                    'failure' => failureResult($failure, $codec),
                    'request' => $request,
                ];
            }

            return [
                'workflow_runtime' => 'php',
                'activity_runtime' => 'python',
                'failure' => null,
                'request' => $request,
            ];
        },
    );

    $worker->registerWorkflow(
        'polyglot.php-to-rust.greeter',
        static function (WorkflowContext $context, array $request): array {
            $echo = $context->activity('polyglot.php-to-rust.echo', [$request]);

            return [
                'workflow_runtime' => 'php',
                'activity_runtime' => is_array($echo) ? ($echo['runtime'] ?? null) : null,
                'request' => $request,
                'echo' => $echo,
            ];
        },
    );

    $worker->registerWorkflow(
        'polyglot.php-to-rust.type-roundtrip',
        typeRoundtripWorkflow('polyglot.php-to-rust.echo'),
    );

    $worker->registerWorkflow(
        'polyglot.php-to-rust.binary-type-roundtrip',
        typeRoundtripWorkflow('polyglot.php-to-rust.binary-echo'),
    );

    $worker->registerWorkflow(
        'polyglot.php.signal-query',
        signalQueryWorkflow(),
    );

    $worker->declareSignal(
        'polyglot.php.signal-query',
        'polyglot-signal',
        static fn (array $value): mixed => null,
    );

    $worker->registerQuery(
        'polyglot.php.signal-query',
        'state',
        static function (QueryContext $context) use ($codec): array {
            $signals = signalValues($context, $codec, 'polyglot-signal');

            return [
                'workflow_runtime' => 'php',
                'stage' => $signals === [] ? 'waiting' : 'signaled',
                'signal_count' => count($signals),
                'signals' => $signals,
                'request' => queryWorkflowInput($context, $codec),
            ];
        },
    );
}

function installShutdownHandlers(bool &$shutdown): void
{
    if (! function_exists('pcntl_async_signals') || ! function_exists('pcntl_signal')) {
        return;
    }

    pcntl_async_signals(true);
    pcntl_signal(SIGINT, static function () use (&$shutdown): void {
        $shutdown = true;
    });
    pcntl_signal(SIGTERM, static function () use (&$shutdown): void {
        $shutdown = true;
    });
}

/** Retry an explicitly empty capacity refusal without ending the manual worker. */
function pollManualTask(Closure $poll, bool &$shutdown): array
{
    try {
        return $poll();
    } catch (ServerException $exception) {
        if ($exception->status !== 429
            || $exception->reason !== 'long_poll_capacity_exhausted'
            || ! PollResponse::isTransientFailure($exception)) {
            throw $exception;
        }

        $response = $exception->details;
        $deadline = microtime(true) + max(0.05, $response['retry_after_seconds'] ?? 1);
        fwrite(STDERR, "polyglot php poll capacity exhausted; waiting before retry\n");
        while (! $shutdown && ($remaining = $deadline - microtime(true)) > 0) {
            usleep((int) min(100000, max(1, $remaining * 1000000)));
        }

        return $response;
    }
}

function runActivityWorker(Client $client, string $workerId, string $taskQueue, int $pollTimeout): void
{
    $client->registerWorker($workerId, $taskQueue, [], ACTIVITY_TYPES, ['graceful_shutdown']);
    fwrite(STDOUT, sprintf(
        "polyglot php activity worker registered: id=%s queue=%s types=[%s]\n",
        $workerId,
        $taskQueue,
        implode(',', ACTIVITY_TYPES),
    ));

    $shutdown = false;
    installShutdownHandlers($shutdown);
    while (! $shutdown) {
        $client->heartbeatWorker($workerId, ['activity_available' => 1]);
        $poll = pollManualTask(
            static fn (): array => $client->pollActivityTaskResponse($workerId, $taskQueue, $pollTimeout),
            $shutdown,
        );
        if (PollResponse::isTerminal($poll)) {
            break;
        }
        $task = $poll['task'] ?? null;
        if (! is_array($task)) {
            continue;
        }

        handleManualActivityTask($client, $workerId, $task);
    }
}

/** @param array<string, mixed> $task */
function handleManualActivityTask(Client $client, string $workerId, array $task): void
{
    $taskId = (string) ($task['task_id'] ?? '');
    $attemptId = (string) ($task['activity_attempt_id'] ?? $task['attempt_id'] ?? '');
    $leaseOwner = (string) ($task['lease_owner'] ?? $workerId);
    $activityType = (string) ($task['activity_type'] ?? '');
    try {
        assertAvroTaskPayloadCodec($task);
        $arguments = decodeArguments($client->payloadCodec(), $task['arguments'] ?? null);
        if ($activityType === 'polyglot.python-to-php.typed-error') {
            $client->failActivityTask(
                $taskId,
                $attemptId,
                $leaseOwner,
                'php activity planned typed failure',
                'PolyglotPhpTypedError',
                true,
                [
                    'origin' => 'php',
                    'code' => 'PHP_TYPED_ERROR',
                    'structured' => [
                        'language' => 'php',
                        'request' => $arguments[0] ?? null,
                    ],
                ],
            );

            return;
        }

        $request = is_array($arguments[0] ?? null) ? $arguments[0] : [];
        $result = match ($activityType) {
            'polyglot.php.marker' => runtimeMarker($activityType, $request),
            'polyglot.php.describe' => describeRuntime($activityType, $request),
            'polyglot.python-to-php.marker' => runtimeMarker($activityType, $request),
            'polyglot.python-to-php.describe' => describeRuntime($activityType, $request),
            'polyglot.python-to-php.echo', 'polyglot.rust-to-php.echo' => echoValue($request),
            'polyglot.python-to-php.binary-echo', 'polyglot.rust-to-php.binary-echo' => echoNativeBinaryValue($request),
            default => throw new RuntimeException("No PHP activity is registered for {$activityType}."),
        };
        $client->completeActivityTask($taskId, $attemptId, $leaseOwner, $result);
    } catch (Throwable $exception) {
        $client->failActivityTask(
            $taskId,
            $attemptId,
            $leaseOwner,
            $exception->getMessage(),
            $exception::class,
            true,
        );
    }
}

function runQueryWorker(Client $client, string $workerId, string $taskQueue, int $pollTimeout): void
{
    $client->registerWorker(
        $workerId,
        $taskQueue,
        ['polyglot.php.signal-query'],
        [],
        ['query_tasks', 'graceful_shutdown'],
    );
    fwrite(STDOUT, sprintf(
        "polyglot php query worker registered: id=%s queue=%s types=[polyglot.php.signal-query]\n",
        $workerId,
        $taskQueue,
    ));

    $shutdown = false;
    installShutdownHandlers($shutdown);
    $codec = $client->payloadCodec();
    while (! $shutdown) {
        $client->heartbeatWorker($workerId, ['workflow_available' => 1]);
        $poll = pollManualTask(
            static fn (): array => $client->pollQueryTaskResponse($workerId, $taskQueue, $pollTimeout),
            $shutdown,
        );
        if (PollResponse::isTerminal($poll)) {
            break;
        }
        $task = $poll['task'] ?? null;
        if (! is_array($task)) {
            continue;
        }

        handleManualQueryTask($client, $workerId, $task, $codec);
    }
}

/** @param array<string, mixed> $task */
function handleManualQueryTask(Client $client, string $workerId, array $task, PayloadCodec $codec): void
{
    $taskId = (string) ($task['query_task_id'] ?? $task['task_id'] ?? '');
    $attempt = (int) ($task['query_task_attempt'] ?? 1);
    $leaseOwner = (string) ($task['lease_owner'] ?? $workerId);
    try {
        assertAvroTaskPayloadCodec($task);
        $context = new QueryContext(
            (string) ($task['workflow_id'] ?? ''),
            (string) ($task['run_id'] ?? ''),
            is_array($task['history_events'] ?? null) ? array_values($task['history_events']) : [],
            $task,
        );
        $signals = signalValues($context, $codec, 'polyglot-signal');
        $client->completeQueryTask($taskId, $leaseOwner, $attempt, [
            'workflow_runtime' => 'php',
            'stage' => $signals === [] ? 'waiting' : 'signaled',
            'signal_count' => count($signals),
            'signals' => $signals,
            'request' => queryWorkflowInput($context, $codec),
        ]);
    } catch (Throwable $exception) {
        $client->failQueryTask($taskId, $leaseOwner, $attempt, $exception->getMessage());
    }
}

function verifyReplayFixtures(): void
{
    $fixture = json_decode(
        (string) file_get_contents(__DIR__.'/replay_fixtures/pre-binary-activity-split.json'),
        true,
        flags: JSON_THROW_ON_ERROR,
    );
    $client = new Client('http://replay.invalid');
    $codec = $client->payloadCodec();
    $replayer = new Replayer($codec);

    foreach ($fixture['cases'] ?? [] as $case) {
        $scheduledType = $case['history'][0]['payload']['activity_type'] ?? null;
        $result = $replayer->replay(
            typeRoundtripWorkflow((string) $scheduledType),
            $case['history'],
            $case['input'],
            $case['task_queue'],
            [
                'workflow_id' => 'upgrade-'.$case['direction'],
                'run_id' => 'pre-binary-split-'.$case['direction'],
            ],
        );

        if (($case['expected_state'] ?? null) === 'waiting') {
            if ($result->commands !== []) {
                throw new RuntimeException("{$case['name']}: unresolved activity emitted a duplicate command.");
            }

            continue;
        }

        $command = $result->commands[0] ?? null;
        if (! is_array($command) || ($command['type'] ?? null) !== 'complete_workflow') {
            throw new RuntimeException("{$case['name']}: completed history did not replay to completion.");
        }
        $output = $codec->decodeEnvelope($command['result'] ?? null);
        if (($output['activity_runtime'] ?? null) !== ($case['expected_activity_runtime'] ?? null)) {
            throw new RuntimeException("{$case['name']}: replayed activity runtime changed.");
        }
        if (($output['binary_evidence']['workflow']['base64'] ?? null) !== ($case['input'][0]['binary_base64'] ?? null)) {
            throw new RuntimeException("{$case['name']}: replayed native bytes changed.");
        }
    }

    fwrite(STDOUT, sprintf(
        "php upgrade replay fixtures passed: %d\n",
        count($fixture['cases'] ?? []),
    ));
}

function runStandaloneWorker(): void
{
    $options = commandOptions();
    $mode = option($options, 'mode', 'workflow');
    if ($mode === 'replay-fixtures') {
        verifyReplayFixtures();

        return;
    }

    $serverUrl = option($options, 'server-url', (string) getenv('DURABLE_WORKFLOW_SERVER_URL'));
    $token = option($options, 'token', (string) (getenv('DURABLE_WORKFLOW_AUTH_TOKEN') ?: 'test-token'));
    $namespace = option($options, 'namespace', (string) (getenv('DURABLE_WORKFLOW_NAMESPACE') ?: 'default'));
    $defaultQueue = $mode === 'activity'
        ? (string) (getenv('POLYGLOT_PY2PHP_TASK_QUEUE') ?: 'polyglot-python-to-php')
        : (string) (getenv('POLYGLOT_PHP2PY_TASK_QUEUE') ?: 'polyglot-php-to-python');
    $taskQueue = option($options, 'task-queue', $defaultQueue);
    $workerId = option(
        $options,
        'worker-id',
        sprintf('php-%s-worker-%s-%d', $mode, gethostname() ?: 'host', getmypid()),
    );
    $pollTimeout = max(0, (int) option($options, 'poll-timeout', '5'));

    if ($serverUrl === '') {
        throw new RuntimeException('Set DURABLE_WORKFLOW_SERVER_URL or pass --server-url.');
    }
    if (! in_array($mode, ['workflow', 'activity', 'query'], true)) {
        throw new RuntimeException('Expected --mode=workflow, --mode=activity, --mode=query, or --mode=replay-fixtures.');
    }

    $cooperative = getenv('POLYGLOT_TIMER_COOPERATIVE') === '1';
    $client = new Client(
        $serverUrl,
        token: $token,
        namespace: $namespace,
    );
    if ($mode === 'activity') {
        runActivityWorker($client, $workerId, $taskQueue, $pollTimeout);

        return;
    }
    if ($mode === 'query') {
        runQueryWorker($client, $workerId, $taskQueue, $pollTimeout);

        return;
    }

    $diagnosticListener = getenv('POLYGLOT_WORKER_DIAGNOSTICS') === '1'
        ? static function (string $event, array $context): void {
            $record = ['event' => $event];
            foreach (['worker_id', 'operation', 'attempt', 'delay_seconds', 'poll_status', 'reason'] as $key) {
                if (array_key_exists($key, $context)) {
                    $record[$key] = $context[$key];
                }
            }
            $exception = $context['exception'] ?? null;
            if ($exception instanceof \DurableWorkflow\Exception\ServerException) {
                $record['status'] = $exception->status;
                $record['reason'] = $exception->reason;
            }
            fwrite(STDERR, json_encode($record, JSON_THROW_ON_ERROR)."\n");
        }
        : null;
    $worker = new Worker($client, $taskQueue, $workerId,
        diagnosticListener: $diagnosticListener, enableCooperativeCancellation: $cooperative);
    configureWorkflows($worker, $client->payloadCodec());
    fwrite(STDOUT, sprintf(
        "polyglot php worker starting: id=%s queue=%s types=[%s]\n",
        $workerId,
        $taskQueue,
        implode(',', WORKFLOW_TYPES),
    ));
    $worker->run($pollTimeout);
}

if (realpath((string) ($_SERVER['SCRIPT_FILENAME'] ?? '')) === __FILE__) {
    runStandaloneWorker();
}
