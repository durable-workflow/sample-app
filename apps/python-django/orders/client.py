from durable_workflow import Client


def durable_workflow_client() -> Client:
    """A Server client for one request. Use it with ``async with``.

    The Server URL, token and namespace come from the shared
    ``DURABLE_WORKFLOW_*`` environment variables.
    """
    return Client.from_env()


def workflow_id(order_id: str) -> str:
    return f"order-{order_id}"
