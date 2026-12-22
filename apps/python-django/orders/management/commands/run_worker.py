import asyncio
import signal

from django.conf import settings
from django.core.management.base import BaseCommand
from durable_workflow import Worker

from orders.activities import charge_payment, release_inventory, reserve_inventory
from orders.client import durable_workflow_client
from orders.workflows import OrderApproval


class Command(BaseCommand):
    help = "Run the Durable Workflow worker for orders until SIGINT or SIGTERM."

    def handle(self, *args, **options):
        asyncio.run(self.run_worker())

    async def run_worker(self):
        task_queue = settings.DURABLE_WORKFLOW_TASK_QUEUE
        async with durable_workflow_client() as client:
            worker = Worker(
                client,
                task_queue=task_queue,
                workflows=[OrderApproval],
                activities=[reserve_inventory, charge_payment, release_inventory],
                # Delivers a cancellation request to the workflow, so it can clean up.
                capabilities=["cooperative_cancellation"],
            )
            # Stop polling and finish in-flight tasks before exiting.
            loop = asyncio.get_running_loop()
            for signum in (signal.SIGINT, signal.SIGTERM):
                loop.add_signal_handler(signum, lambda: asyncio.ensure_future(worker.stop()))
            self.stdout.write(f"Worker polling task queue {task_queue}")
            await worker.run()
