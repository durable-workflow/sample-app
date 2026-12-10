package durable

import (
	"time"

	dw "go.durable-workflow.com/sdk"
	"go.durable-workflow.com/sdk/workflow"
)

// App names this app in every order view.
const App = "go-laravel"

// Orders of this amount or more wait for a person to approve them.
const ApprovalThresholdCents = 10000

type Order struct {
	OrderID                string `json:"order_id"`
	Item                   string `json:"item"`
	Quantity               int64  `json:"quantity"`
	AmountCents            int64  `json:"amount_cents"`
	ApprovalTimeoutSeconds int64  `json:"approval_timeout_seconds"`
}

type OrderView struct {
	OrderID       string  `json:"order_id"`
	Stage         string  `json:"stage"`
	ReservationID *string `json:"reservation_id"`
	PaymentID     *string `json:"payment_id"`
	App           string  `json:"app"`
}

type Decision struct {
	Approved bool `json:"approved"`
}

const (
	StageReserving        = "reserving"
	StageAwaitingApproval = "awaiting_approval"
	StageCharging         = "charging"
	StageCompleted        = "completed"
	StageRejected         = "rejected"
	StageExpired          = "expired"
)

// The names the Server knows the workflow, its approval signal and its
// status query by.
var (
	OrderApproval = dw.Workflow[Order, OrderView]("orders.approval")
	Approval      = dw.Signal[Decision]("approval")
	Status        = dw.Query[dw.Unit, OrderView]("status")
)

// orderState is the workflow's state. The approval signal and the status
// query reach it through the workflow context.
type orderState struct {
	view     OrderView
	decision *Decision
}

type stateKey struct{}

// approveOrder is the workflow. Each activity call and the approval wait are
// recorded by the Server, so a restarted worker resumes where it stopped.
func approveOrder(ctx workflow.Context, order Order) (OrderView, error) {
	state := &orderState{view: OrderView{OrderID: order.OrderID, Stage: StageReserving, App: App}}
	ctx = workflow.WithValue(ctx, stateKey{}, state)

	reservationID, err := workflow.CallActivity(ctx, reserveInventory, order)
	if err != nil {
		return OrderView{}, err
	}
	state.view.ReservationID = &reservationID

	if order.AmountCents >= ApprovalThresholdCents {
		state.view.Stage = StageAwaitingApproval
		// A durable timer bounds the wait: it fires on time even if no
		// worker is running when the window closes.
		decided, err := workflow.AwaitCondition(ctx, workflow.ConditionOptions{
			Key:      "approval",
			Revision: "v1",
			Timeout:  time.Duration(order.ApprovalTimeoutSeconds) * time.Second,
		}, func() bool { return state.decision != nil })
		if err != nil {
			return OrderView{}, err
		}
		if !decided || !state.decision.Approved {
			if _, err := workflow.CallActivity(ctx, releaseInventory, Reservation{ReservationID: reservationID}); err != nil {
				return OrderView{}, err
			}
			state.view.Stage = StageRejected
			if !decided {
				state.view.Stage = StageExpired
			}
			return state.view, nil
		}
	}

	state.view.Stage = StageCharging
	paymentID, err := workflow.CallActivity(ctx, chargePayment, order)
	if err != nil {
		return OrderView{}, err
	}
	state.view.PaymentID = &paymentID
	state.view.Stage = StageCompleted
	return state.view, nil
}

// decide handles the approval signal. The first decision stands.
func decide(ctx workflow.Context, decision Decision) error {
	state := ctx.Value(stateKey{}).(*orderState)
	if state.decision == nil {
		state.decision = &decision
	}
	return nil
}

// status answers the status query.
func status(ctx workflow.ReadOnlyContext, _ dw.Unit) (OrderView, error) {
	return ctx.Value(stateKey{}).(*orderState).view, nil
}
