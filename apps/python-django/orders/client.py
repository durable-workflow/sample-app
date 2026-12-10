from django.conf import settings
from durable_workflow import Client


def durable_workflow_client() -> Client:
    """A Server client for one request. Use it with ``async with``."""
    config = settings.DURABLE_WORKFLOW
    return Client(config["SERVER_URL"], token=config["AUTH_TOKEN"], namespace=config["NAMESPACE"])


def workflow_id(order_id: str) -> str:
    return f"order-{order_id}"
