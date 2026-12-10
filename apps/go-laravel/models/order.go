package models

import "time"

// Order keeps the workflow and run IDs that the Server returned when the
// order's workflow started. Later requests use them to address that run.
type Order struct {
	ID          string    `json:"order_id" db:",ulid"`
	Item        string    `json:"item"`
	Quantity    int64     `json:"quantity"`
	AmountCents int64     `json:"amount_cents"`
	WorkflowID  string    `json:"workflow_id"`
	RunID       string    `json:"run_id"`
	CreatedAt   time.Time `json:"created_at"`
	UpdatedAt   time.Time `json:"updated_at"`
}
