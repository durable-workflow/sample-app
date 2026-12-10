//! Settings from the environment, with the defaults from apps/README.md.

use std::env;

pub struct Config {
    pub port: u16,
    pub server_url: String,
    pub auth_token: String,
    pub namespace: String,
    pub task_queue: String,
    pub approval_timeout_seconds: u64,
}

impl Config {
    pub fn from_env() -> Self {
        Self {
            port: parse("PORT", 8005),
            server_url: var("DURABLE_WORKFLOW_SERVER_URL", "http://localhost:8080"),
            auth_token: var("DURABLE_WORKFLOW_AUTH_TOKEN", "dev-token"),
            namespace: var("DURABLE_WORKFLOW_NAMESPACE", "default"),
            task_queue: var("DURABLE_WORKFLOW_TASK_QUEUE", "orders-rust-axum"),
            approval_timeout_seconds: parse("ORDER_APPROVAL_TIMEOUT_SECONDS", 300),
        }
    }
}

fn var(name: &str, default: &str) -> String {
    env::var(name)
        .ok()
        .filter(|value| !value.is_empty())
        .unwrap_or_else(|| default.to_owned())
}

fn parse<T: std::str::FromStr>(name: &str, default: T) -> T {
    match env::var(name) {
        Ok(value) if !value.is_empty() => value
            .parse()
            .unwrap_or_else(|_| panic!("{name} must be a number, got {value:?}")),
        _ => default,
    }
}
