<?php

use App\Http\Controllers\OrderController;
use Illuminate\Support\Facades\Route;

Route::post('/orders', [OrderController::class, 'store']);
Route::get('/orders/{orderId}', [OrderController::class, 'show']);
Route::post('/orders/{orderId}/approval', [OrderController::class, 'approve']);
Route::post('/orders/{orderId}/cancellation', [OrderController::class, 'cancel']);
