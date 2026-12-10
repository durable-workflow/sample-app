package migrations

import (
	"context"

	"go.laravel.com/schema"
)

func createOrdersTable(ctx context.Context) error {
	return schema.Create(ctx, "orders", func(table *schema.Blueprint) {
		table.ULID("id").Primary()
		table.String("item")
		table.Integer("quantity")
		table.BigInteger("amount_cents")
		table.String("workflow_id").Unique()
		table.String("run_id")
		table.Timestamps()
	})
}
