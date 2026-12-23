//! An axum app whose orders are Durable Workflow workflows. The web server and
//! the worker that runs the workflow and its activities share this process.

mod config;
mod routes;
mod workflow;

use std::sync::Arc;
use std::time::Duration;

use durable_workflow::{Client, Worker};
use tokio::net::TcpListener;
use tokio::sync::watch;

use crate::config::Config;
use crate::routes::AppState;

#[tokio::main]
async fn main() -> Result<(), Box<dyn std::error::Error>> {
    let config = Config::from_env();
    let client = Client::builder(&config.server_url)
        .namespace(&config.namespace)
        .token(Some(config.auth_token.clone()))
        .build()?;

    // Short long-polls let the worker stop within a few seconds of SIGTERM.
    // Cooperative cancellation delivers a cancellation request to the workflow,
    // so it can clean up.
    let mut worker = Worker::new(client.clone(), &config.task_queue)
        .poll_timeout(Duration::from_secs(5))
        .cooperative_cancellation(true);
    workflow::register(&mut worker)?;

    // Ctrl+C or SIGTERM stops the web server first, and then the worker: a request
    // that asks a workflow for its status still needs the worker for the answer.
    let (stop, stopped) = watch::channel(false);
    tokio::spawn(async move {
        shutdown_signal().await;
        stop.send_replace(true);
    });

    let listener = TcpListener::bind(("0.0.0.0", config.port)).await?;
    println!(
        "rust-axum on http://localhost:{}, worker polling {}",
        config.port, config.task_queue
    );
    let app = routes::router(Arc::new(AppState { client, config }));
    let server = axum::serve(listener, app).with_graceful_shutdown(wait_for(stopped));
    let (close, closed) = watch::channel(false);

    // If either one fails, the other stops too.
    tokio::try_join!(
        async {
            server.await?;
            close.send_replace(true);
            Ok::<_, Box<dyn std::error::Error>>(())
        },
        async { worker.run_until(wait_for(closed)).await.map_err(Box::from) },
    )?;
    Ok(())
}

async fn wait_for(mut stopped: watch::Receiver<bool>) {
    let _ = stopped.wait_for(|stopped| *stopped).await;
}

async fn shutdown_signal() {
    let ctrl_c = tokio::signal::ctrl_c();
    let mut terminate = tokio::signal::unix::signal(tokio::signal::unix::SignalKind::terminate())
        .expect("install the SIGTERM handler");
    tokio::select! {
        _ = ctrl_c => {}
        _ = terminate.recv() => {}
    }
}
