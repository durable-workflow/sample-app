//! HTTP handlers that start, signal and query order workflows.

use std::sync::Arc;

use axum::extract::rejection::JsonRejection;
use axum::extract::{Path, State};
use axum::http::StatusCode;
use axum::response::{Html, IntoResponse, Response};
use axum::routing::{get, post};
use axum::{Json, Router};
use durable_workflow::{CancelOptions, Client, Error, Uuid, Value, json};
use serde::Deserialize;

use crate::config::Config;
use crate::workflow::{Order, WORKFLOW_TYPE};

pub struct AppState {
    pub client: Client,
    pub config: Config,
}

pub fn router(state: Arc<AppState>) -> Router {
    Router::new()
        .route("/", get(index))
        .route("/healthz", get(|| async { StatusCode::OK }))
        .route("/orders", post(place_order))
        .route("/orders/{order_id}", get(show_order))
        .route("/orders/{order_id}/approval", post(decide))
        .route("/orders/{order_id}/cancellation", post(cancel))
        .with_state(state)
}

async fn index() -> Html<&'static str> {
    Html(include_str!("../static/index.html"))
}

#[derive(Deserialize)]
struct NewOrder {
    item: String,
    quantity: i64,
    amount_cents: i64,
}

async fn place_order(
    State(state): State<Arc<AppState>>,
    input: Result<Json<NewOrder>, JsonRejection>,
) -> Result<Response, AppError> {
    let Json(input) = input.map_err(|rejection| AppError::Invalid(rejection.body_text()))?;
    if input.item.trim().is_empty() || input.quantity < 1 || input.amount_cents < 1 {
        return Err(AppError::Invalid(
            "item is required, and quantity and amount_cents must be positive".into(),
        ));
    }

    let order_id = Uuid::new_v4().simple().to_string();
    let workflow_id = workflow_id(&order_id);
    let order = Order {
        order_id: order_id.clone(),
        item: input.item,
        quantity: input.quantity,
        amount_cents: input.amount_cents,
        approval_timeout_seconds: state.config.approval_timeout_seconds,
    };
    let workflow = state
        .client
        .start_workflow(WORKFLOW_TYPE, &state.config.task_queue, &workflow_id, order)
        .await?;

    let body = json!({
        "order_id": order_id,
        "workflow_id": workflow_id,
        "run_id": workflow.run_id,
    });
    Ok((StatusCode::ACCEPTED, Json(body)).into_response())
}

/// The `status` query while the order runs, the workflow result once it closed.
/// A cancelled run has no result, and the query still answers for it.
async fn show_order(
    State(state): State<Arc<AppState>>,
    Path(order_id): Path<String>,
) -> Result<Json<Value>, AppError> {
    let workflow_id = workflow_id(&order_id);
    let workflow = state.client.describe_workflow(&workflow_id).await?;
    if workflow.is_terminal() && workflow.status.as_deref() != Some("cancelled") {
        return workflow.output.map(Json).ok_or_else(|| {
            AppError::Failed(format!("order {order_id} ended {:?}", workflow.status))
        });
    }
    let mut view = state
        .client
        .query_workflow(&workflow_id, "status", json!([]))
        .await?;
    if workflow.is_terminal() {
        view["stage"] = json!("cancelled");
    }
    Ok(Json(view))
}

#[derive(Deserialize)]
struct Decision {
    approved: bool,
}

async fn decide(
    State(state): State<Arc<AppState>>,
    Path(order_id): Path<String>,
    input: Result<Json<Decision>, JsonRejection>,
) -> Result<Response, AppError> {
    let Json(decision) = input.map_err(|rejection| AppError::Invalid(rejection.body_text()))?;
    state
        .client
        .signal_workflow(
            &workflow_id(&order_id),
            "approval",
            json!({ "approved": decision.approved }),
        )
        .await?;

    let body = json!({ "order_id": order_id, "approved": decision.approved });
    Ok((StatusCode::ACCEPTED, Json(body)).into_response())
}

/// Cancels the workflow. It learns of it where it waits, and releases the
/// inventory before it ends.
async fn cancel(
    State(state): State<Arc<AppState>>,
    Path(order_id): Path<String>,
) -> Result<Response, AppError> {
    state
        .client
        .cancel_workflow(&workflow_id(&order_id), CancelOptions::new())
        .await?;
    Ok((StatusCode::ACCEPTED, Json(json!({ "order_id": order_id }))).into_response())
}

fn workflow_id(order_id: &str) -> String {
    format!("order-{order_id}")
}

pub enum AppError {
    NotFound,
    Closed,
    Invalid(String),
    Failed(String),
}

impl From<Error> for AppError {
    fn from(error: Error) -> Self {
        match error {
            Error::Http { status, .. } if status.as_u16() == 404 => Self::NotFound,
            Error::Http { body, .. } if body.contains("run_not_active") => Self::Closed,
            Error::WorkflowCommandRejected(refusal) if refusal.status == 404 => Self::NotFound,
            Error::WorkflowCommandRejected(refusal) if refusal.reason == "run_not_active" => {
                Self::Closed
            }
            Error::QueryFailed(failure) if failure.status == 404 => Self::NotFound,
            // The reason is for the log, not for the visitor.
            error => {
                eprintln!("durable workflow request failed: {error}");
                Self::Failed("the workflow server refused the request".to_owned())
            }
        }
    }
}

impl IntoResponse for AppError {
    fn into_response(self) -> Response {
        let (status, message) = match self {
            Self::NotFound => (StatusCode::NOT_FOUND, "order not found".to_owned()),
            Self::Closed => (StatusCode::CONFLICT, "order is already closed".to_owned()),
            Self::Invalid(message) => (StatusCode::UNPROCESSABLE_ENTITY, message),
            Self::Failed(message) => (StatusCode::BAD_GATEWAY, message),
        };
        (status, Json(json!({ "message": message }))).into_response()
    }
}
