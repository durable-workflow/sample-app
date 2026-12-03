package main

import (
	"context"
	"crypto/rand"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"os/signal"
	"runtime/debug"
	"syscall"
	"time"

	dw "go.durable-workflow.com/sdk"
	"go.durable-workflow.com/sdk/client"
	"go.durable-workflow.com/sdk/worker"
	"go.durable-workflow.com/sdk/workflow"
)

type greetingInput struct {
	Name string `json:"name"`
}

type greetingResult struct {
	Greeting        string        `json:"greeting"`
	Input           greetingInput `json:"input"`
	ActivityRuntime string        `json:"activity_runtime"`
	WorkflowRuntime string        `json:"workflow_runtime"`
}

type scenario struct {
	WorkflowType     string        `json:"workflow_type"`
	ActivityType     string        `json:"activity_type"`
	WorkflowIDPrefix string        `json:"workflow_id_prefix"`
	Input            greetingInput `json:"input"`
}

func greet(_ context.Context, input greetingInput) (greetingResult, error) {
	return greetingResult{
		Greeting:        fmt.Sprintf("Hello, %s, from the Sample App Go playground", input.Name),
		Input:           input,
		ActivityRuntime: "go",
	}, nil
}

func runWorker(ctx context.Context, config worker.RegistrationConfig, authored scenario) error {
	var registry worker.Registry
	activity := dw.Activity[greetingInput, greetingResult](authored.ActivityType)
	ref := dw.Workflow[greetingInput, greetingResult](authored.WorkflowType)
	if err := worker.RegisterActivity(&registry, activity, greet); err != nil {
		return err
	}
	if err := worker.RegisterWorkflow(&registry, ref, func(ctx workflow.Context, input greetingInput) (greetingResult, error) {
		result, err := workflow.CallActivity(ctx, activity, input)
		if err != nil {
			return greetingResult{}, err
		}
		result.WorkflowRuntime = "go"
		return result, nil
	}); err != nil {
		return err
	}
	err := worker.New(&registry, config).Run(ctx)
	if errors.Is(err, context.Canceled) {
		return nil
	}
	return err
}

func start(ctx context.Context, config client.Config, queue string, authored scenario) error {
	sdk, err := client.New(config)
	if err != nil {
		return err
	}
	module, err := sdkIdentity()
	if err != nil {
		return err
	}
	ctx, cancel := context.WithTimeout(ctx, 90*time.Second)
	defer cancel()
	ref := dw.Workflow[greetingInput, greetingResult](authored.WorkflowType)
	handle, err := client.Start(ctx, sdk, ref, client.StartOptions{
		WorkflowID: authored.WorkflowIDPrefix + "-" + rand.Text(),
		TaskQueue:  queue,
	}, authored.Input)
	if err != nil {
		return err
	}
	result, err := handle.Result(ctx)
	if err != nil {
		return err
	}
	return json.NewEncoder(os.Stdout).Encode(struct {
		WorkflowID string         `json:"workflow_id"`
		RunID      string         `json:"run_id"`
		Result     greetingResult `json:"result"`
		SDK        string         `json:"sdk_go"`
	}{handle.WorkflowID, handle.RunID, result, module})
}

func sdkIdentity() (string, error) {
	if info, ok := debug.ReadBuildInfo(); ok {
		for _, module := range info.Deps {
			if module.Path == "go.durable-workflow.com/sdk" && module.Replace == nil && module.Sum != "" {
				return module.Path + "@" + module.Version, nil
			}
		}
	}
	return "", errors.New("build the playground with a published Go SDK module and its checksum")
}

func run(ctx context.Context, args []string) error {
	if len(args) != 1 || (args[0] != "worker" && args[0] != "start") {
		return errors.New("usage: playground-go worker|start")
	}
	var authored scenario
	if err := json.Unmarshal([]byte(os.Getenv("SAMPLE_APP_PLAYGROUND_SCENARIO")), &authored); err != nil {
		return errors.New("set SAMPLE_APP_PLAYGROUND_SCENARIO through scripts/playground go")
	}
	endpoint := os.Getenv("DURABLE_WORKFLOW_RUNTIME_URL")
	namespace := os.Getenv("DURABLE_WORKFLOW_NAMESPACE")
	queue := os.Getenv("DURABLE_WORKFLOW_TASK_QUEUE")
	if args[0] == "worker" {
		return runWorker(ctx, worker.RegistrationConfig{
			Endpoint: endpoint, Namespace: namespace, TaskQueue: queue,
			WorkerID: os.Getenv("DURABLE_WORKFLOW_WORKER_ID"),
			Token:    os.Getenv("DURABLE_WORKFLOW_WORKER_TOKEN"),
		}, authored)
	}
	return start(ctx, client.Config{
		Endpoint: endpoint, Namespace: namespace, Token: os.Getenv("DURABLE_WORKFLOW_CLIENT_TOKEN"),
	}, queue, authored)
}

func main() {
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	err := run(ctx, os.Args[1:])
	stop()
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
