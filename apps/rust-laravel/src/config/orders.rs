use laravel::config::Section;

#[derive(Debug, Clone, Section)]
pub struct Orders {
    /// How long an order of $100 or more waits for approval.
    #[env("ORDER_APPROVAL_TIMEOUT_SECONDS", default = 300)]
    pub approval_timeout_seconds: u64,
}
