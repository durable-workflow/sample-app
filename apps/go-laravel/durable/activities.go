package durable

import (
	"context"
	"log/slog"

	dw "go.durable-workflow.com/sdk"
	"go.laravel.com/str"
)

// The activities simulate the order's side effects. Each returns a generated
// ID, and nothing leaves the app.

var (
	reserveInventory = dw.Activity[Order, string]("orders.reserve_inventory")
	chargePayment    = dw.Activity[Order, string]("orders.charge_payment")
	releaseInventory = dw.Activity[Reservation, dw.Unit]("orders.release_inventory")
)

// Reservation is the input of ReleaseInventory. Go SDK activities take one
// struct argument.
type Reservation struct {
	ReservationID string `json:"reservation_id"`
}

func ReserveInventory(ctx context.Context, order Order) (string, error) {
	id := "rsv_" + str.ULID()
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
	id := "pay_" + str.ULID()
	slog.InfoContext(ctx, "charged payment", "order_id", order.OrderID, "amount_cents", order.AmountCents, "payment_id", id)
	return id, nil
}

func ReleaseInventory(ctx context.Context, reservation Reservation) (dw.Unit, error) {
	slog.InfoContext(ctx, "released inventory", "reservation_id", reservation.ReservationID)
	return dw.Unit{}, nil
}
