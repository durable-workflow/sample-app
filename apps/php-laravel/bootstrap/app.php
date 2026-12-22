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

        // The Server answers 404 for a workflow ID it doesn't know, an unknown
        // order, and 409 for a signal to a closed run, an order that is closed.
        $exceptions->report(fn (ServerException $exception) => in_array($exception->status, [404, 409], true) ? false : null);
        $exceptions->render(fn (ServerException $exception) => match ($exception->status) {
            404 => response()->json(['message' => 'Order not found.'], 404),
            409 => response()->json(['message' => 'Order is already closed.'], 409),
            default => null,
        });
    })->create();
