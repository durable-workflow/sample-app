package routes

import (
	"go.laravel.com/config"
	"go.laravel.com/routing"

	"app/handlers/orders"
)

// API registers the JSON routes under /orders, the APIPrefix in bootstrap/app.go.
func API(route *routing.Router, cfg *config.Config) {
	route.Post("/", orders.Store)
	route.Get("/{order}", orders.Show)
	route.Post("/{order}/approval", orders.Approve)
	route.Post("/{order}/cancellation", orders.Cancel)
}
