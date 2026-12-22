package durable

import (
	"errors"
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
	StagePaymentFailed    = "payment_failed"
	StageCancelled        = "cancelled"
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

// activityOptions apply to every activity. A worker can be killed in the middle of
// one. The Server then starts it again after the time limit. Without a retry
// policy, the order would fail.
var activityOptions = workflow.ActivityOptions{
	StartToCloseTimeout: 30 * time.Second,
	RetryPolicy: &workflow.ActivityRetryPolicy{
		MaxAttempts: 5,
		Backoff:     []time.Duration{2 * time.Second},
	},
}

// approveOrder is the workflow. Each activity call and the approval wait are
// recorded by the Server, so a restarted worker resumes where it stopped.
func approveOrder(ctx workflow.Context, order Order) (OrderView, error) {
	state := &orderState{view: OrderView{OrderID: order.OrderID, Stage: StageReserving, App: App}}
	ctx = workflow.WithValue(ctx, stateKey{}, state)

	// The saga records how to undo each step once the step is done.
	saga := workflow.NewSaga(workflow.SagaOptions{})

	reservationID, err := workflow.CallActivityWithOptions(ctx, reserveInventory, order, activityOptions)
	if err != nil {
		return OrderView{}, state.cancel(ctx, saga, err)
	}
	state.view.ReservationID = &reservationID
	saga.AddCompensation("release-inventory", func(ctx workflow.Context) error {
		_, err := workflow.CallActivityWithOptions(ctx, releaseInventory, Reservation{ReservationID: reservationID}, activityOptions)
		return err
	})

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
			return OrderView{}, state.cancel(ctx, saga, err)
		}
		if !decided || !state.decision.Approved {
			if err := saga.Compensate(ctx, nil); err != nil {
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
	paymentID, err := workflow.CallActivityWithOptions(ctx, chargePayment, order, activityOptions)
	var declined *dw.ActivityError
	if errors.As(err, &declined) {
		if err := saga.Compensate(ctx, nil); err != nil {
			return OrderView{}, err
		}
		state.view.Stage = StagePaymentFailed
		return state.view, nil
	}
	if err != nil {
		// A request that arrives during the charge can leave a payment behind. A
		// real app looks it up by its idempotency key here and refunds it.
		return OrderView{}, state.cancel(ctx, saga, err)
	}
	state.view.PaymentID = &paymentID
	state.view.Stage = StageCompleted
	return state.view, nil
}

// cancel undoes the finished steps when err is a cancellation request, and
// returns the error the workflow ends with. The run then closes as cancelled.
func (state *orderState) cancel(ctx workflow.Context, saga *workflow.Saga, err error) error {
	err = saga.Compensate(ctx, err)
	if _, cancelled := err.(*workflow.CancellationError); cancelled {
		state.view.Stage = StageCancelled
	}
	return err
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
