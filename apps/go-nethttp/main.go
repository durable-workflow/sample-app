// Command go-nethttp is an order-approval app on net/http and the Durable
// Workflow Go SDK.
//
//	go-nethttp serve    the web app
//	go-nethttp worker   the worker that runs the workflow and its activities
package main

import (
	"context"
	"crypto/rand"
	"errors"
	"fmt"
	"os"
	"os/signal"
	"strconv"
	"syscall"

	"go.durable-workflow.com/sdk/worker"
)

type config struct {
	port            string
	serverURL       string
	token           string
	namespace       string
	taskQueue       string
	approvalTimeout int
}

func loadConfig() (config, error) {
	cfg := config{
		port:      env("PORT", "8002"),
		serverURL: env("DURABLE_WORKFLOW_SERVER_URL", "http://localhost:8080"),
		token:     env("DURABLE_WORKFLOW_AUTH_TOKEN", "dev-token"),
		namespace: env("DURABLE_WORKFLOW_NAMESPACE", "default"),
		taskQueue: env("DURABLE_WORKFLOW_TASK_QUEUE", "orders-"+app),
	}
	timeout, err := strconv.Atoi(env("ORDER_APPROVAL_TIMEOUT_SECONDS", "300"))
	if err != nil || timeout < 1 {
		return cfg, errors.New("ORDER_APPROVAL_TIMEOUT_SECONDS must be a whole number of seconds")
	}
	cfg.approvalTimeout = timeout
	return cfg, nil
}

func env(name, fallback string) string {
	if value := os.Getenv(name); value != "" {
		return value
	}
	return fallback
}

// runWorker polls the task queue for workflow and activity tasks until ctx ends.
func runWorker(ctx context.Context, cfg config) error {
	var registry worker.Registry
	if err := register(&registry); err != nil {
		return err
	}
	err := worker.New(&registry, worker.RegistrationConfig{
		Endpoint:  cfg.serverURL,
		Token:     cfg.token,
		Namespace: cfg.namespace,
		TaskQueue: cfg.taskQueue,
		WorkerID:  app + "-" + rand.Text(),
	}).Run(ctx)
	if errors.Is(err, context.Canceled) {
		return nil
	}
	return err
}

func main() {
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	cfg, err := loadConfig()
	if err == nil {
		command := "serve"
		if len(os.Args) > 1 {
			command = os.Args[1]
		}
		switch command {
		case "serve":
			err = serve(ctx, cfg)
		case "worker":
			err = runWorker(ctx, cfg)
		default:
			err = fmt.Errorf("unknown command %q; use serve or worker", command)
		}
	}
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
