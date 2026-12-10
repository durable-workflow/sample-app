package main

import (
	"context"
	"crypto/rand"
	"embed"
	"encoding/json"
	"errors"
	"fmt"
	"html/template"
	"log/slog"
	"net/http"
	"strings"
	"sync"
	"time"

	dw "go.durable-workflow.com/sdk"
	"go.durable-workflow.com/sdk/client"
)

//go:embed templates
var templates embed.FS

var page = template.Must(template.ParseFS(templates, "templates/index.html"))

type server struct {
	cfg config
	sdk *client.Client

	// runs maps each order ID to the run the Server started for it. The Go
	// SDK addresses signals, queries and results to an exact run, so the
	// app keeps the run ID; a production app saves it with the order.
	mu   sync.Mutex
	runs map[string]string
}

func serve(ctx context.Context, cfg config) error {
	sdk, err := client.New(client.Config{Endpoint: cfg.serverURL, Token: cfg.token, Namespace: cfg.namespace})
	if err != nil {
		return err
	}
	s := &server{cfg: cfg, sdk: sdk, runs: make(map[string]string)}

	mux := http.NewServeMux()
	mux.HandleFunc("GET /{$}", s.index)
	mux.HandleFunc("GET /healthz", func(w http.ResponseWriter, _ *http.Request) { w.WriteHeader(http.StatusOK) })
	mux.HandleFunc("POST /orders", s.placeOrder)
	mux.HandleFunc("GET /orders/{id}", s.showOrder)
	mux.HandleFunc("POST /orders/{id}/approval", s.decide)

	httpServer := &http.Server{Addr: ":" + cfg.port, Handler: mux, ReadHeaderTimeout: 10 * time.Second}
	go func() {
		<-ctx.Done()
		shutdown, cancel := context.WithTimeout(context.Background(), 10*time.Second)
		defer cancel()
		httpServer.Shutdown(shutdown)
	}()
	slog.Info("listening", "addr", httpServer.Addr)
	if err := httpServer.ListenAndServe(); !errors.Is(err, http.ErrServerClosed) {
		return err
	}
	return nil
}

func (s *server) index(w http.ResponseWriter, _ *http.Request) {
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	page.Execute(w, map[string]string{"App": app, "Threshold": fmt.Sprintf("$%d", approvalThresholdCents/100)})
}

// placeOrder starts an orders.approval workflow for a new order.
func (s *server) placeOrder(w http.ResponseWriter, r *http.Request) {
	var input struct {
		Item        string `json:"item"`
		Quantity    int    `json:"quantity"`
		AmountCents int    `json:"amount_cents"`
	}
	if err := json.NewDecoder(r.Body).Decode(&input); err != nil ||
		strings.TrimSpace(input.Item) == "" || input.Quantity < 1 || input.AmountCents < 1 {
		writeJSON(w, http.StatusUnprocessableEntity, map[string]string{
			"error": "item, a quantity of at least 1 and a positive amount_cents are required",
		})
		return
	}

	order := Order{
		OrderID:                strings.ToLower(rand.Text()),
		Item:                   input.Item,
		Quantity:               input.Quantity,
		AmountCents:            input.AmountCents,
		ApprovalTimeoutSeconds: s.cfg.approvalTimeout,
	}
	run, err := client.Start(r.Context(), s.sdk, orderApproval, client.StartOptions{
		WorkflowID: "order-" + order.OrderID,
		TaskQueue:  s.cfg.taskQueue,
	}, order)
	if err != nil {
		serverError(w, err)
		return
	}
	s.mu.Lock()
	s.runs[order.OrderID] = run.RunID
	s.mu.Unlock()

	writeJSON(w, http.StatusAccepted, map[string]string{
		"order_id": order.OrderID, "workflow_id": run.WorkflowID, "run_id": run.RunID,
	})
}

// showOrder answers with the status query while the workflow runs and with
// its result once it has closed.
func (s *server) showOrder(w http.ResponseWriter, r *http.Request) {
	run, ok := s.run(r.PathValue("id"))
	if !ok {
		http.NotFound(w, r)
		return
	}
	view, err := client.Query(r.Context(), run, status, dw.Unit{})
	if err != nil || closed(view.Stage) {
		// A final stage means the workflow has returned, so read its result.
		ctx, cancel := context.WithTimeout(r.Context(), 10*time.Second)
		defer cancel()
		view, err = run.Result(ctx)
	}
	if err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, view)
}

// decide sends the approval signal to an order's workflow.
func (s *server) decide(w http.ResponseWriter, r *http.Request) {
	run, ok := s.run(r.PathValue("id"))
	if !ok {
		http.NotFound(w, r)
		return
	}
	var decision struct {
		Approved *bool `json:"approved"`
	}
	if err := json.NewDecoder(r.Body).Decode(&decision); err != nil || decision.Approved == nil {
		writeJSON(w, http.StatusUnprocessableEntity, map[string]string{"error": "approved must be true or false"})
		return
	}
	if err := client.Signal(r.Context(), run, approval, Decision{Approved: *decision.Approved}); err != nil {
		serverError(w, err)
		return
	}
	writeJSON(w, http.StatusAccepted, map[string]any{"order_id": r.PathValue("id"), "approved": *decision.Approved})
}

func (s *server) run(orderID string) (*client.Handle[OrderView], bool) {
	s.mu.Lock()
	runID, ok := s.runs[orderID]
	s.mu.Unlock()
	if !ok {
		return nil, false
	}
	run, err := client.SelectRun[OrderView](s.sdk, "order-"+orderID, runID)
	return run, err == nil
}

func closed(stage string) bool {
	return stage == stageCompleted || stage == stageRejected || stage == stageExpired
}

func writeJSON(w http.ResponseWriter, code int, body any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(code)
	json.NewEncoder(w).Encode(body)
}

func serverError(w http.ResponseWriter, err error) {
	slog.Error("durable workflow request failed", "error", err)
	writeJSON(w, http.StatusBadGateway, map[string]string{"error": "the workflow server could not handle the request"})
}
