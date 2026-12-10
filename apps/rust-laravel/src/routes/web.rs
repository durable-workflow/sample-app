use laravel::prelude::*;

pub fn routes(route: &mut Router) {
    route.view("/", "orders");
}
