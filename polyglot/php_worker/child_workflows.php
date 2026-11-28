<?php

declare(strict_types=1);

use DurableWorkflow\Attribute\Signal;
use DurableWorkflow\Attribute\Workflow;
use DurableWorkflow\Exception\ChildWorkflowFailed;
use DurableWorkflow\Exception\WorkflowCancelled;
use DurableWorkflow\Worker;
use DurableWorkflow\Worker\CancellationPolicy;
use DurableWorkflow\Worker\ParentClosePolicy;
use DurableWorkflow\Worker\WorkflowContext;

function phpChildCleanup(WorkflowContext $context, WorkflowCancelled $cancelled, string $role, bool $hold = false): void
{
    $cancellation = $context->cancellationContext();
    if ($cancellation === null || $cancellation !== $cancelled->context) {
        throw new LogicException('Child cancellation lacks its committed workflow context.');
    }
    $context->cancellationShield(function () use ($context, $cancellation, $role, $hold): void {
        $entry = [
            'role' => $role, 'stage' => 'entry', 'runtime' => 'php',
            'context' => $cancellation->toArray(), 'remaining' => $cancellation->remaining(),
        ];
        $context->sideEffect(static fn (): array => $entry);
        if ($hold) {
            $context->waitCondition(static fn (): bool => $context->signals('child-finish') !== [], 'child-cleanup-finish');
        } else {
            $context->sleep($role === 'child' ? 10 : 1);
        }
        $finished = [
            'role' => $role, 'stage' => 'finished', 'runtime' => 'php',
            'context' => $cancellation->toArray(), 'remaining' => $cancellation->remaining(),
        ];
        $context->sideEffect(static fn (): array => $finished);
    });
}

function phpChildQueue(string $runtime): string
{
    $queue = getenv('DURABLE_WORKFLOW_TASK_QUEUE');

    return is_string($queue) && $queue !== '' ? $queue : 'polyglot-'.$runtime;
}

function phpChildResult(WorkflowContext $context, string $runtime, string $value, string $behavior): array
{
    try {
        $options = ['queue' => phpChildQueue($runtime)];
        $type = 'sample-app.child-matrix.'.$runtime.'.child';
        if (str_starts_with($behavior, 'close-')) {
            $policy = ParentClosePolicy::from(substr($behavior, 6));
            $childBehavior = $policy === ParentClosePolicy::RequestCancellation ? 'cancel' : 'wait';
            $options['parent_close_policy'] = $policy;
            $selection = $context->select([
                'child' => $context->deferChildWorkflow($type, [$value, $childBehavior], $options),
                'close' => $context->deferCondition(static fn (): bool => $context->signals('parent-finish') !== [], 'parent-finish'),
            ]);
            if ($selection->key !== 'close' || !$selection->succeeded()) {
                throw new LogicException('The original parent-close signal must win the selection.');
            }

            return ['parent_runtime' => 'php', 'closed_with_open_child' => true];
        }
        if ($behavior === 'cancel') {
            $options['cancellation_policy'] = CancellationPolicy::WaitCancellationCompleted;
            $options['parent_close_policy'] = ParentClosePolicy::RequestCancellation;
        } elseif (in_array($behavior, ['try_cancel', 'abandon'], true)) {
            $options['cancellation_policy'] = CancellationPolicy::from($behavior);
            $options['parent_close_policy'] = ParentClosePolicy::Abandon;
        }
        $result = $context->childWorkflow($type, [$value, $behavior], $options);

        return ['parent_runtime' => 'php', 'child_result' => $result];
    } catch (WorkflowCancelled $cancelled) {
        phpChildCleanup($context, $cancelled, 'parent');

        return ['cleanup' => 'finished'];
    } catch (ChildWorkflowFailed $failure) {
        return ['parent_runtime' => 'php', 'child_failure' => [
            'type' => 'ChildWorkflowFailed',
            'message' => $failure->getMessage(),
            'child_type' => $failure->workflowType,
        ]];
    }
}

final class PhpChildWorkflow
{
    #[Workflow('sample-app.child-matrix.php.child')]
    public function run(WorkflowContext $context, string $value, string $behavior = 'complete'): array
    {
        if ($behavior === 'fail') {
            throw new RuntimeException('child-probe-failure: '.$value);
        }
        if (in_array($behavior, ['wait', 'cancel', 'try_cancel', 'abandon'], true)) {
            try {
                $context->waitCondition(static fn (): bool => $context->signals('child-finish') !== [], 'child-finish');
            } catch (WorkflowCancelled $cancelled) {
                phpChildCleanup($context, $cancelled, 'child', $behavior === 'try_cancel');
            }
        } elseif ($behavior !== 'complete') {
            throw new InvalidArgumentException('Unknown child behavior.');
        }

        return ['value' => $value, 'runtime' => 'php'];
    }

    #[Signal('child-finish')]
    public function finish(): void {}
}

trait PhpParentCloseSignal
{
    #[Signal('parent-finish')]
    public function finish(): void {}
}

final class PhpParentPhpWorkflow
{
    use PhpParentCloseSignal;

    #[Workflow('sample-app.child-matrix.php.parent-php')]
    public function run(WorkflowContext $context, string $value, string $behavior = 'complete'): array
    {
        return phpChildResult($context, 'php', $value, $behavior);
    }
}

final class PhpParentPythonWorkflow
{
    use PhpParentCloseSignal;

    #[Workflow('sample-app.child-matrix.php.parent-python')]
    public function run(WorkflowContext $context, string $value, string $behavior = 'complete'): array
    {
        return phpChildResult($context, 'python', $value, $behavior);
    }
}

final class PhpParentRustWorkflow
{
    use PhpParentCloseSignal;

    #[Workflow('sample-app.child-matrix.php.parent-rust')]
    public function run(WorkflowContext $context, string $value, string $behavior = 'complete'): array
    {
        return phpChildResult($context, 'rust', $value, $behavior);
    }
}

function configureChildWorkflows(Worker $worker): void
{
    $worker->register(PhpChildWorkflow::class, PhpParentPhpWorkflow::class,
        PhpParentPythonWorkflow::class, PhpParentRustWorkflow::class);
}
