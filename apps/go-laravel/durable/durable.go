package durable

import (
	"errors"

	"go.durable-workflow.com/sdk/worker"
)

// Register adds this application's workflows and activities to the worker.
func Register(registry *worker.Registry) error {
	return errors.Join(
		worker.RegisterWorkflow(registry, OrderApproval, approveOrder),
		worker.RegisterSignal(registry, OrderApproval, Approval, decide),
		worker.RegisterQuery(registry, OrderApproval, Status, status),
		worker.RegisterActivity(registry, reserveInventory, ReserveInventory),
		worker.RegisterActivity(registry, chargePayment, ChargePayment),
		worker.RegisterActivity(registry, releaseInventory, ReleaseInventory),
	)
}
