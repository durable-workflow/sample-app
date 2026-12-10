<?php

return [
    // How long an order of $100 or more waits for someone to approve it.
    'approval_timeout_seconds' => (int) env('ORDER_APPROVAL_TIMEOUT_SECONDS', 300),
];
