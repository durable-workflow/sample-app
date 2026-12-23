package main

import (
	"context"
	"crypto/rand"
	"log/slog"

	dw "go.durable-workflow.com/sdk"
)

// The activities simulate the order's side effects. Each returns a generated
// ID, and nothing leaves the app.

// Reservation is the input of ReleaseInventory. Go SDK activities take one
// struct argument.
type Reservation struct {
	ReservationID string `json:"reservation_id"`
}

func ReserveInventory(ctx context.Context, order Order) (string, error) {
	id := "rsv_" + rand.Text()
	slog.InfoContext(ctx, "reserved inventory", "order_id", order.OrderID, "reservation_id", id)
	return id, nil
}

func ChargePayment(ctx context.Context, order Order) (string, error) {
	if order.Item == "declined" {
		// A declined card stays declined, so say that trying again won't help.
		// Any other error is tried again until the activity succeeds.
		return "", &dw.ApplicationError{Type: "PaymentDeclined", Message: "the card was declined", NonRetryable: true}
	}
	// A retry can charge again. A real payment API takes a key that stays the
	// same, such as the order ID, and charges once.
	id := "pay_" + rand.Text()
	slog.InfoContext(ctx, "charged payment", "order_id", order.OrderID, "amount_cents", order.AmountCents, "payment_id", id)
	return id, nil
}

func ReleaseInventory(ctx context.Context, reservation Reservation) (dw.Unit, error) {
	slog.InfoContext(ctx, "released inventory", "reservation_id", reservation.ReservationID)
	return dw.Unit{}, nil
}
