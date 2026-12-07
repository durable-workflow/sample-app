package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log"
	"os"
	"os/signal"
	"path/filepath"
	"runtime/debug"
	"syscall"
	"time"

	dw "go.durable-workflow.com/sdk"
	"go.durable-workflow.com/sdk/worker"
	"go.durable-workflow.com/sdk/workflow"
)

const activityPrefix = "sample-app.activity-recovery."

type recoveryRequest struct {
	CaseID          string `json:"case_id"`
	ActivityRuntime string `json:"activity_runtime"`
	Scenario        string `json:"scenario"`
}

type claimReceipt struct {
	CaseID     string `json:"case_id"`
	Runtime    string `json:"runtime"`
	SDKVersion string `json:"sdk_version"`
	PID        int64  `json:"pid"`
	TaskID     string `json:"task_id"`
	AttemptID  string `json:"activity_attempt_id"`
	WorkerID   string `json:"lease_owner"`
	Attempt    int64  `json:"attempt_number"`
}

type workflowResult struct {
	Runtime  string       `json:"workflow_runtime"`
	Activity claimReceipt `json:"activity"`
}

func runWorkflow(ctx workflow.Context, input recoveryRequest) (workflowResult, error) {
	if !supportedScenario(input.Scenario) {
		return workflowResult{}, errors.New("unsupported Go preview recovery scenario")
	}
	switch input.ActivityRuntime {
	case "php", "python", "rust":
	default:
		return workflowResult{}, errors.New("unsupported peer activity runtime")
	}
	attemptTimeout, totalTimeout := 20*time.Second, 120*time.Second
	if input.Scenario == "total-deadline" {
		attemptTimeout, totalTimeout = 30*time.Second, 30*time.Second
	}
	ref := dw.Activity[recoveryRequest, claimReceipt](activityPrefix + input.ActivityRuntime + ".work")
	result, err := workflow.CallActivityWithOptions(ctx, ref, input, workflow.ActivityOptions{
		TaskQueue:              "activity-recovery-activity-" + input.ActivityRuntime,
		StartToCloseTimeout:    attemptTimeout,
		ScheduleToCloseTimeout: totalTimeout,
		RetryPolicy:            &workflow.ActivityRetryPolicy{MaxAttempts: 2, Backoff: []time.Duration{2 * time.Second}},
	})
	var failure *dw.ActivityError
	if errors.As(err, &failure) && failure.TimeoutKind == "schedule_to_close" && failure.TimeoutMessage != "" {
		return workflowResult{}, &dw.ApplicationError{
			Type: "activity.schedule_to_close", Message: failure.TimeoutMessage,
			NonRetryable: true, Cause: err,
		}
	}
	return workflowResult{Runtime: "go", Activity: result}, err
}

func supportedScenario(scenario string) bool {
	switch scenario {
	case "retry", "worker-loss", "total-deadline", "retry-exhaustion":
		return true
	default:
		return false
	}
}

func installedSDK() (string, error) {
	build, ok := debug.ReadBuildInfo()
	if ok {
		for _, dep := range build.Deps {
			if dep.Path == "go.durable-workflow.com/sdk" && dep.Replace == nil && dep.Version != "(devel)" {
				return "durable-workflow-go/" + dep.Version, nil
			}
		}
	}
	return "", errors.New("Go fixture requires a published SDK module")
}

func activity(ctx context.Context, input recoveryRequest) (claimReceipt, error) {
	if !supportedScenario(input.Scenario) || input.ActivityRuntime != "go" || input.CaseID == "" ||
		filepath.Base(input.CaseID) != input.CaseID {
		return claimReceipt{}, errors.New("invalid Go activity recovery request")
	}
	info, ok := worker.ActivityInfoFromContext(ctx)
	if !ok || info.ExecutionID == "" || info.AttemptNumber < 1 || info.AttemptNumber > 2 {
		return claimReceipt{}, errors.New("activity callback is missing the exact activity attempt identity")
	}
	sdkVersion, err := installedSDK()
	if err != nil {
		return claimReceipt{}, err
	}
	receipt := claimReceipt{
		CaseID: input.CaseID, Runtime: "go", SDKVersion: sdkVersion,
		PID: int64(os.Getpid()), TaskID: info.TaskID, AttemptID: info.AttemptID,
		WorkerID: info.WorkerID, Attempt: int64(info.AttemptNumber),
	}
	wire, err := json.Marshal(receipt)
	if err != nil {
		return claimReceipt{}, err
	}
	directory := os.Getenv("ACTIVITY_RECOVERY_PROOF")
	path := filepath.Join(directory, fmt.Sprintf("%s.attempt-%d.json", input.CaseID, info.AttemptNumber))
	temporary := path + ".pending"
	if err := os.WriteFile(temporary, wire, 0600); err != nil {
		return claimReceipt{}, err
	}
	if err := os.Rename(temporary, path); err != nil {
		return claimReceipt{}, err
	}
	if info.AttemptNumber == 1 {
		if input.Scenario == "worker-loss" {
			<-ctx.Done()
			return claimReceipt{}, ctx.Err()
		}
		if err := waitForRelease(ctx, filepath.Join(directory, input.CaseID+".first-release")); err != nil {
			return claimReceipt{}, err
		}
		return claimReceipt{}, errors.New("injected first-attempt failure")
	}
	if err := waitForRelease(ctx, filepath.Join(directory, input.CaseID+".release")); err != nil {
		return claimReceipt{}, err
	}
	if input.Scenario == "retry-exhaustion" {
		return claimReceipt{}, errors.New("injected second-attempt failure")
	}
	return receipt, nil
}

func waitForRelease(ctx context.Context, marker string) error {
	ticker := time.NewTicker(25 * time.Millisecond)
	defer ticker.Stop()
	for {
		if _, err := os.Stat(marker); err == nil {
			return nil
		} else if !errors.Is(err, os.ErrNotExist) {
			return err
		}
		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-ticker.C:
		}
	}
}

func run(ctx context.Context) error {
	mode := os.Getenv("ACTIVITY_RECOVERY_MODE")
	var registry worker.Registry
	switch mode {
	case "workflow":
		if err := worker.RegisterWorkflow(&registry, dw.Workflow[recoveryRequest, workflowResult](activityPrefix+"go"), runWorkflow); err != nil {
			return err
		}
	case "activity":
		if err := worker.RegisterActivity(&registry, dw.Activity[recoveryRequest, claimReceipt](activityPrefix+"go.work"), activity); err != nil {
			return err
		}
	default:
		return errors.New("unknown Go recovery worker mode")
	}
	queue := "activity-recovery-" + mode + "-go"
	timeout := 2
	return worker.New(&registry, worker.RegistrationConfig{
		Endpoint: os.Getenv("DURABLE_WORKFLOW_SERVER_URL"), Token: os.Getenv("DURABLE_WORKFLOW_AUTH_TOKEN"),
		TaskQueue: queue, WorkerID: queue + "-" + os.Getenv("HOSTNAME"), PollTimeoutSeconds: &timeout,
	}).Run(ctx)
}

func main() {
	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGTERM, syscall.SIGINT)
	defer stop()
	if err := run(ctx); err != nil && !errors.Is(err, context.Canceled) {
		log.Fatal(err)
	}
}
