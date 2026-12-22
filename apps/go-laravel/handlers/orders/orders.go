package orders

import (
	"context"
	"errors"
	"fmt"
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
	return web.View("orders", map[string]string{
		"App":       durable.App,
		"Threshold": fmt.Sprintf("$%d", durable.ApprovalThresholdCents/100),
	})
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
		return web.Fail(err)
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
		return web.Fail(err)
	}
	description, err := run.Describe(r)
	if err != nil {
		return web.Fail(err)
	}
	var view durable.OrderView
	cancelled := description.Status == dw.RunStatusCancelled // a cancelled run has no result
	if !description.Closed || cancelled {
		view, err = client.Query(r, run, durable.Status, dw.Unit{})
	}
	if (description.Closed && !cancelled) || err != nil {
		// The run has closed, possibly just after Describe, so read its result.
		ctx, cancel := context.WithTimeout(r, 10*time.Second)
		defer cancel()
		view, err = run.Result(ctx)
	}
	if err != nil {
		return web.Fail(err)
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
		return web.Fail(err)
	}
	form, err := r.Validate[Decide]()
	if err != nil {
		return web.Fail(err)
	}
	if err := client.Signal(r, run, durable.Approval, durable.Decision{Approved: *form.Approved}); err != nil {
		return closedOrFail(err)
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
		return web.Fail(err)
	}
	if _, err := run.RequestCancellation(r, client.CancellationOptions{}); err != nil {
		return closedOrFail(err)
	}
	return web.JSON(map[string]string{"order_id": r.PathValue("order")}).WithStatus(http.StatusAccepted)
}

// closedOrFail is a 409 when the Server refused a request because the order's
// run has closed.
func closedOrFail(err error) *web.Response {
	var refusal *client.Error
	if errors.As(err, &refusal) && refusal.StatusCode == http.StatusConflict {
		return web.Abortf(http.StatusConflict, "order is already closed")
	}
	return web.Fail(err)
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
