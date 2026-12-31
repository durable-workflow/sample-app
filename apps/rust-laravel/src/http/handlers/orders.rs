use durable_workflow_laravel::durable_workflow::{self, Uuid};
use durable_workflow_laravel::{DurableWorkflow, StartOptions};
use laravel::config::Section;
use laravel::prelude::*;
use serde_json::{Value, json};

use crate::config::orders::Orders;
use crate::workflows::order_approval::{Order, WORKFLOW_TYPE};

#[laravel::input]
#[validate(anyone)]
pub struct StoreOrder {
    #[validate(required)]
    item: String,
    #[validate(min_value(1))]
    quantity: i64,
    #[validate(min_value(1))]
    amount_cents: i64,
}

/// Start the order's workflow.
pub async fn store(
    workflows: Inject<DurableWorkflow>,
    orders: Section<Orders>,
    Valid(input): Valid<StoreOrder>,
) -> laravel::Result<(StatusCode, Json<Value>)> {
    let order_id = Uuid::new_v4().simple().to_string();
    let order = Order {
        order_id: order_id.clone(),
        item: input.item,
        quantity: input.quantity,
        amount_cents: input.amount_cents,
        approval_timeout_seconds: orders.approval_timeout_seconds,
    };
    let workflow = workflows
        .start_with(WORKFLOW_TYPE, order, StartOptions::new().id(workflow_id(&order_id)))
        .await
        .map_err(refusal_or)?;

    Ok((
        StatusCode::ACCEPTED,
        Json(json!({
            "order_id": order_id,
            "workflow_id": workflow.id(),
            "run_id": workflow.run_id(),
        })),
    ))
}

/// The `status` query while the order runs, the workflow result once it has closed. A cancelled run
/// has no result, and the query still answers for it.
pub async fn show(
    workflows: Inject<DurableWorkflow>,
    Params(order_id): Params<String>,
) -> laravel::Result<Json<Value>> {
    let workflow = workflows.workflow(workflow_id(&order_id));
    let handle = workflow.handle().expect("the facade is backed by a Server");
    let description = handle.describe().await.map_err(refusal_or)?;
    if description.is_terminal() && description.status.as_deref() != Some("cancelled") {
        let result = description
            .output
            .ok_or_else(|| laravel::abort_with(502, format!("order {order_id} ended {:?}", description.status)))?;
        return Ok(Json(result));
    }

    let mut view: Value = workflow.query("status", ()).await.map_err(refusal_or)?;
    if description.is_terminal() {
        view["stage"] = "cancelled".into();
    }
    Ok(Json(view))
}

#[laravel::input]
#[validate(anyone)]
pub struct Decision {
    #[validate(required)]
    approved: bool,
}

/// Send the `approval` signal that the waiting workflow reads.
pub async fn approve(
    workflows: Inject<DurableWorkflow>,
    Params(order_id): Params<String>,
    Valid(decision): Valid<Decision>,
) -> laravel::Result<(StatusCode, Json<Value>)> {
    workflows
        .signal(
            &workflow_id(&order_id),
            "approval",
            json!({ "approved": decision.approved }),
        )
        .await
        .map_err(refusal_or)?;

    Ok((
        StatusCode::ACCEPTED,
        Json(json!({ "order_id": order_id, "approved": decision.approved })),
    ))
}

/// Cancel the workflow. It learns of it where it waits, and releases the inventory before it ends.
pub async fn cancel(
    workflows: Inject<DurableWorkflow>,
    Params(order_id): Params<String>,
) -> laravel::Result<(StatusCode, Json<Value>)> {
    workflows.cancel(&workflow_id(&order_id), None).await.map_err(refusal_or)?;

    Ok((StatusCode::ACCEPTED, Json(json!({ "order_id": order_id }))))
}

fn workflow_id(order_id: &str) -> String {
    format!("order-{order_id}")
}

/// An unknown order is a `404` and a closed one a `409`. Any other refusal is a `502`, and its reason
/// is for the log, not for the visitor.
fn refusal_or(error: impl Into<durable_workflow_laravel::Error>) -> laravel::Error {
    let error = error.into();
    match error.sdk() {
        Some(durable_workflow::Error::Http { status, .. }) if status.as_u16() == 404 => laravel::abort(404),
        Some(durable_workflow::Error::Http { body, .. }) if body.contains("run_not_active") => {
            laravel::abort_with(409, "order is already closed")
        }
        Some(durable_workflow::Error::WorkflowCommandRejected(refusal)) if refusal.status == 404 => laravel::abort(404),
        Some(durable_workflow::Error::WorkflowCommandRejected(refusal)) if refusal.reason == "run_not_active" => {
            laravel::abort_with(409, "order is already closed")
        }
        Some(durable_workflow::Error::QueryFailed(failure)) if failure.status == 404 => laravel::abort(404),
        _ => {
            tracing::error!(%error, "durable workflow request failed");
            laravel::abort_with(502, "the workflow server refused the request")
        }
    }
}
