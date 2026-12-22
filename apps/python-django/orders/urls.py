from django.urls import path

from . import views

urlpatterns = [
    path("", views.index, name="index"),
    path("healthz", views.healthz, name="healthz"),
    path("orders", views.place_order, name="place-order"),
    path("orders/<str:order_id>", views.order_detail, name="order-detail"),
    path("orders/<str:order_id>/approval", views.decide_approval, name="decide-approval"),
    path("orders/<str:order_id>/cancellation", views.cancel_order, name="cancel-order"),
]
