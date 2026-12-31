<?php

use DurableWorkflow\Exception\ServerException;
use Illuminate\Foundation\Application;
use Illuminate\Foundation\Configuration\Exceptions;
use Illuminate\Foundation\Configuration\Middleware;

return Application::configure(basePath: dirname(__DIR__))
    ->withRouting(
        web: __DIR__.'/../routes/web.php',
        api: __DIR__.'/../routes/api.php',
        apiPrefix: '',
        health: '/healthz',
    )
    ->withMiddleware(function (Middleware $middleware): void {
        //
    })
    ->withExceptions(function (Exceptions $exceptions): void {
        $exceptions->shouldRenderJsonWhen(fn ($request) => $request->expectsJson() || $request->is('orders*'));

        // The Server doesn't know the workflow ID of an unknown order, and
        // refuses a signal to a closed run. The reason of any other refusal is
        // for the log, not for the visitor.
        $expected = fn (ServerException $exception) => $exception->status === 404 || $exception->reason === 'run_not_active';
        $exceptions->report(fn (ServerException $exception) => $expected($exception) ? false : null);
        $exceptions->render(fn (ServerException $exception) => match (true) {
            $exception->status === 404 => response()->json(['message' => 'Order not found.'], 404),
            $exception->reason === 'run_not_active' => response()->json(['message' => 'Order is already closed.'], 409),
            default => response()->json(['message' => 'The workflow server refused the request.'], 502),
        });
    })->create();
