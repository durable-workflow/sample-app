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
            // The integration reads the shared DURABLE_WORKFLOW_* settings in apps/README.md
            // itself; this app only picks its port and its own default task queue.
            if let Some(port) = env.get("PORT") {
                config.server.port = port;
            }
            if env.get::<String>("DURABLE_WORKFLOW_TASK_QUEUE").is_none() {
                config.section_mut::<DurableWorkflowConfig>().task_queue = "orders-rust-laravel".to_owned();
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
