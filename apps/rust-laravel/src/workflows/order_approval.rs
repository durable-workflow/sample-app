//! The order-approval workflow, its `status` query and its activities.

use std::sync::Arc;
use std::time::Duration;

use durable_workflow_laravel::durable_workflow::{Result, Uuid, WorkflowInstance};
use durable_workflow_laravel::prelude::*;
use laravel::Application;
use serde::{Deserialize, Serialize};

pub const WORKFLOW_TYPE: &str = "orders.approval";
const APP: &str = "rust-laravel";

/// Orders of $100 or more wait for a person to approve them.
const APPROVAL_THRESHOLD_CENTS: i64 = 10_000;

/// The workflow's input.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Order {
    pub order_id: String,
    pub item: String,
    pub quantity: i64,
    pub amount_cents: i64,
    pub approval_timeout_seconds: u64,
}

#[derive(Clone, Copy, Debug, Default, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Stage {
    #[default]
    Reserving,
    AwaitingApproval,
    Charging,
    Completed,
    Rejected,
    Expired,
}

/// What the `status` query and the workflow result return.
#[derive(Clone, Debug, Default, Serialize, Deserialize)]
pub struct OrderView {
    pub order_id: String,
    pub stage: Stage,
    pub reservation_id: Option<String>,
    pub payment_id: Option<String>,
    pub app: String,
}

/// Registers the workflow and its activities on the worker that `durable-workflow:work` runs.
pub fn register(mut worker: Worker, app: &Application) -> Result<Worker> {
    // A replayed workflow keeps its state in a `WorkflowInstance`. The worker rebuilds that
    // state from history to answer the `status` query.
    worker.register_typed_replayed_workflow(WORKFLOW_TYPE, OrderView::default, approve_order);
    worker.register_replayed_query(
        WORKFLOW_TYPE,
        "status",
        |_ctx, view: Arc<OrderView>, _args| async move { Ok(serde_json::to_value(&*view)?) },
    );
    worker.declare_workflow_signals(WORKFLOW_TYPE, &["approval"])?;

    // Laravel activities run in the application's scope, so they can use its services.
    worker.register_typed_laravel_activity("orders.reserve_inventory", app, reserve_inventory);
    worker.register_typed_laravel_activity("orders.charge_payment", app, charge_payment);
    worker.register_typed_laravel_activity("orders.release_inventory", app, release_inventory);
    Ok(worker)
}

async fn approve_order(ctx: WorkflowContext, order: Order, view: WorkflowInstance<OrderView>) -> Result<OrderView> {
    view.update(|view| {
        view.order_id = order.order_id.clone();
        view.app = APP.to_owned();
    })?;

    let reservation_id: String = ctx.activity_typed("orders.reserve_inventory", order.clone()).await?;
    view.update(|view| view.reservation_id = Some(reservation_id.clone()))?;

    if order.amount_cents >= APPROVAL_THRESHOLD_CENTS {
        view.update(|view| view.stage = Stage::AwaitingApproval)?;

        // A durable timer bounds the wait: it fires on time even if the worker was stopped in
        // between. `None` means nobody decided in time.
        let decision = ctx
            .next_signal("approval")
            .timeout(Duration::from_secs(order.approval_timeout_seconds))
            .await?;
        let approved = decision
            .as_ref()
            .and_then(|arguments| arguments.first())
            .and_then(|approval| approval["approved"].as_bool());

        if approved != Some(true) {
            let () = ctx.activity_typed("orders.release_inventory", reservation_id).await?;
            let stage = match decision {
                Some(_) => Stage::Rejected,
                None => Stage::Expired,
            };
            return view.update(|view| {
                view.stage = stage;
                view.clone()
            });
        }
    }

    view.update(|view| view.stage = Stage::Charging)?;
    let payment_id: String = ctx.activity_typed("orders.charge_payment", order).await?;
    view.update(|view| {
        view.payment_id = Some(payment_id);
        view.stage = Stage::Completed;
        view.clone()
    })
}

// The activities simulate side effects: they return generated IDs.

async fn reserve_inventory(_ctx: ActivityContext, order: Order) -> laravel::Result<String> {
    let reservation_id = format!("res-{}", Uuid::new_v4().simple());
    tracing::info!(
        order_id = order.order_id,
        item = order.item,
        quantity = order.quantity,
        reservation_id,
        "reserved inventory"
    );
    Ok(reservation_id)
}

async fn charge_payment(_ctx: ActivityContext, order: Order) -> laravel::Result<String> {
    let payment_id = format!("pay-{}", Uuid::new_v4().simple());
    tracing::info!(
        order_id = order.order_id,
        amount_cents = order.amount_cents,
        payment_id,
        "charged payment"
    );
    Ok(payment_id)
}

async fn release_inventory(_ctx: ActivityContext, reservation_id: String) -> laravel::Result<()> {
    tracing::info!(reservation_id, "released inventory");
    Ok(())
}
