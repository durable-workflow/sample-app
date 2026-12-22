use laravel::prelude::*;

use crate::http::handlers::orders;

pub fn routes(route: &mut Router) {
    route.post("/orders", orders::store);
    route.get("/orders/{order_id}", orders::show);
    route.post("/orders/{order_id}/approval", orders::approve);
    route.post("/orders/{order_id}/cancellation", orders::cancel);
}
