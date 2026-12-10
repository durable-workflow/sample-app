use durable_workflow_laravel::{DurableWorkflowConfig, DurableWorkflowServiceProvider};
use laravel::Application;
use laravel::foundation::ApplicationBuilder;

use crate::{routes, workflows};

pub fn configure() -> ApplicationBuilder {
    Application::configure()
        .with_providers(|providers| {
            // Builds the client that handlers inject as `DurableWorkflow`, and the worker that
            // `laravel durable-workflow:work` runs.
            providers.add(DurableWorkflowServiceProvider::new().worker(workflows::register));
        })
        .with_config(|config, env| {
            // These apps share the variable names in apps/README.md. The integration reads the
            // other DURABLE_WORKFLOW_* settings itself.
            if let Some(port) = env.get("PORT") {
                config.server.port = port;
            }
            let durable_workflow = config.section_mut::<DurableWorkflowConfig>();
            if durable_workflow.token.is_none() {
                let token = env.get("DURABLE_WORKFLOW_AUTH_TOKEN");
                durable_workflow.token = Some(token.unwrap_or_else(|| "dev-token".to_owned()));
            }
            if env.get::<String>("DURABLE_WORKFLOW_TASK_QUEUE").is_none() {
                durable_workflow.task_queue = "orders-rust-laravel".to_owned();
            }
        })
        .with_routing(|routing, _| {
            // The orders API answers at /orders rather than /api/orders.
            routing
                .web(routes::web::routes)
                .api(routes::api::routes)
                .api_prefix("")
                .health("/healthz");
        })
}
