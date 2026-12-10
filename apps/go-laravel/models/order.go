package models

import "time"

// Order keeps the workflow ID of the order's workflow. Later requests use it
// to find that workflow's current run on the Server.
type Order struct {
	ID          string    `json:"order_id" db:",ulid"`
	Item        string    `json:"item"`
	Quantity    int64     `json:"quantity"`
	AmountCents int64     `json:"amount_cents"`
	WorkflowID  string    `json:"workflow_id"`
	CreatedAt   time.Time `json:"created_at"`
	UpdatedAt   time.Time `json:"updated_at"`
}
