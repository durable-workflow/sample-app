package migrations

import "go.laravel.com/db"

var All = []db.Migration{
	{Name: "2026_12_10_000000_create_orders_table", Run: createOrdersTable},
}
