package orders

import (
	"errors"
	"log/slog"
	"net/http"
	"time"

	dw "go.durable-workflow.com/sdk"
	"go.durable-workflow.com/sdk/client"
	dwlaravel "go.durable-workflow.com/sdk/integrations/laravel"
	"go.laravel.com/model"
	"go.laravel.com/str"
	"go.laravel.com/validation"
	"go.laravel.com/validation/rule"
	"go.laravel.com/web"

	"app/durable"
	"app/models"
	"app/services"
)

// Index shows the page to place, follow and decide orders.
func Index(r *web.Request) *web.Response {
	return web.View("orders", nil)
}

type StoreOrder struct {
	Item        string `json:"item"`
	Quantity    int64  `json:"quantity"`
	AmountCents int64  `json:"amount_cents"`
}

func (f *StoreOrder) Rules() validation.Rules {
	return validation.For(f,
		rule.Field(&f.Item, rule.Required, rule.Max(255)),
		rule.Field(&f.Quantity, rule.Required, rule.Min(1)),
		rule.Field(&f.AmountCents, rule.Required, rule.Min(1)),
	)
}

// Store starts an orders.approval workflow and saves the order with its
// workflow ID.
func Store(r *web.Request) *web.Response {
	form, err := r.Validate[StoreOrder]()
	if err != nil {
		return web.Fail(err)
	}

	order := models.Order{ID: str.ULID(), Item: form.Item, Quantity: form.Quantity, AmountCents: form.AmountCents}
	run, err := dwlaravel.Start(r, durable.OrderApproval, durable.Order{
		OrderID:                order.ID,
		Item:                   order.Item,
		Quantity:               order.Quantity,
		AmountCents:            order.AmountCents,
		ApprovalTimeoutSeconds: int64(services.From(r).ApprovalTimeout / time.Second),
	}, dwlaravel.ID("order-"+order.ID))
	if err != nil {
		return refused(err)
	}
	order.WorkflowID = run.WorkflowID
	if err := model.Create(r, &order); err != nil {
		return web.Fail(err)
	}

	return web.JSON(map[string]string{
		"order_id": order.ID, "workflow_id": run.WorkflowID, "run_id": run.RunID,
	}).WithStatus(http.StatusAccepted)
}

// Show answers with the status query while the workflow runs and with its
// result once it has closed.
func Show(r *web.Request) *web.Response {
	run, err := selectWorkflow(r)
	if err != nil {
		return refused(err)
	}
	description, err := run.Describe(r)
	if err != nil {
		return refused(err)
	}
	var view durable.OrderView
	cancelled := description.Status == dw.RunStatusCancelled // a cancelled run has no result
	if description.Closed && !cancelled {
		view, err = run.Result(r)
	} else {
		view, err = client.Query(r, run, durable.Status, dw.Unit{})
	}
	if err != nil {
		return refused(err)
	}
	if cancelled {
		view.Stage = durable.StageCancelled
	}
	return web.JSON(view)
}

type Decide struct {
	Approved *bool `json:"approved"`
}

func (f *Decide) Rules() validation.Rules {
	return validation.For(f, rule.Field(&f.Approved, rule.Required))
}

// Approve sends the approval signal to the order's workflow.
func Approve(r *web.Request) *web.Response {
	run, err := selectWorkflow(r)
	if err != nil {
		return refused(err)
	}
	form, err := r.Validate[Decide]()
	if err != nil {
		return web.Fail(err)
	}
	if err := client.Signal(r, run, durable.Approval, durable.Decision{Approved: *form.Approved}); err != nil {
		return refused(err)
	}
	return web.JSON(map[string]any{
		"order_id": r.PathValue("order"), "approved": *form.Approved,
	}).WithStatus(http.StatusAccepted)
}

// Cancel asks the order's workflow to cancel. The workflow receives the request
// where it waits, and releases the inventory before it ends.
func Cancel(r *web.Request) *web.Response {
	run, err := selectWorkflow(r)
	if err != nil {
		return refused(err)
	}
	if _, err := run.Cancel(r, client.CancelOptions{}); err != nil {
		return refused(err)
	}
	return web.JSON(map[string]string{"order_id": r.PathValue("order")}).WithStatus(http.StatusAccepted)
}

// refused is a 409 when the Server refused a request because the order's run has
// closed, and otherwise a 502. The reason is for the log, not for the visitor.
// An error that isn't the SDK's, such as an unknown order, is Laravel's to answer.
func refused(err error) *web.Response {
	var refusal *client.Error
	if !errors.As(err, &refusal) {
		return web.Fail(err)
	}
	if refusal.Code == "run_not_active" {
		return web.Abortf(http.StatusConflict, "order is already closed")
	}
	slog.Error("durable workflow request failed", "error", err)
	return web.Abortf(http.StatusBadGateway, "the workflow server refused the request")
}

// selectWorkflow finds the order in the route, then its workflow's current
// run on the Server. An unknown order is a 404.
func selectWorkflow(r *web.Request) (*client.Handle[durable.OrderView], error) {
	order, err := model.FromRoute[models.Order](r, "order")
	if err != nil {
		return nil, err
	}
	sdk, err := dwlaravel.Client(r)
	if err != nil {
		return nil, err
	}
	return client.SelectWorkflow[durable.OrderView](r, sdk, order.WorkflowID)
}
