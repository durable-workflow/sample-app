package orders

import (
	"context"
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

// Store starts an orders.approval workflow and saves the order with the
// workflow and run IDs that the Server returns.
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
	order.WorkflowID, order.RunID = run.WorkflowID, run.RunID
	if err := model.Create(r, &order); err != nil {
		return web.Fail(err)
	}

	return web.JSON(map[string]string{
		"order_id": order.ID, "workflow_id": order.WorkflowID, "run_id": order.RunID,
	}).WithStatus(http.StatusAccepted)
}

// Show answers with the status query while the workflow runs and with its
// result once it has closed.
func Show(r *web.Request) *web.Response {
	run, err := selectRun(r)
	if err != nil {
		return web.Fail(err)
	}
	view, err := client.Query(r, run, durable.Status, dw.Unit{})
	if err != nil || closed(view.Stage) {
		// A final stage means the workflow has returned, so read its result.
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

// Approve sends the approval signal to the order's workflow run.
func Approve(r *web.Request) *web.Response {
	run, err := selectRun(r)
	if err != nil {
		return web.Fail(err)
	}
	form, err := r.Validate[Decide]()
	if err != nil {
		return web.Fail(err)
	}
	if err := client.Signal(r, run, durable.Approval, durable.Decision{Approved: *form.Approved}); err != nil {
		return web.Fail(err)
	}
	return web.JSON(map[string]any{
		"order_id": r.PathValue("order"), "approved": *form.Approved,
	}).WithStatus(http.StatusAccepted)
}

// selectRun finds the order in the route and binds its saved workflow and
// run IDs to the app's Durable Workflow client. An unknown order is a 404.
func selectRun(r *web.Request) (*client.Handle[durable.OrderView], error) {
	order, err := model.FromRoute[models.Order](r, "order")
	if err != nil {
		return nil, err
	}
	sdk, err := dwlaravel.Client(r)
	if err != nil {
		return nil, err
	}
	return client.SelectRun[durable.OrderView](sdk, order.WorkflowID, order.RunID)
}

func closed(stage string) bool {
	return stage == durable.StageCompleted || stage == durable.StageRejected || stage == durable.StageExpired
}
