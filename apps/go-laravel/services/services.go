package services

import (
	"context"
	"time"

	laravel "go.laravel.com"
	"go.laravel.com/config"
)

type Services struct {
	// ApprovalTimeout is how long a large order waits for a decision.
	ApprovalTimeout time.Duration
}

func New(env *config.Env, app *laravel.App) Services {
	return Services{
		ApprovalTimeout: time.Duration(env.Int("ORDER_APPROVAL_TIMEOUT_SECONDS", 300)) * time.Second,
	}
}

func From(ctx context.Context) *Services {
	return laravel.ServicesOf[*Services](ctx)
}
