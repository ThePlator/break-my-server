"""Runs inside a container on the sandbox's network, and prints one JSON line per test order.

python -m bms_health_checker <sandbox id> <health limits as JSON>
"""

import asyncio
import signal
import sys
from contextlib import suppress

import httpx

from bms_common.health import Check
from bms_common.limits import HealthLimits
from bms_health_checker.orders import Customer, send_traffic, watch


def show(check: Check) -> None:
    print(check.model_dump_json(), flush=True)


async def main(sandbox_id: str, limits: HealthLimits) -> None:
    def visit() -> httpx.AsyncClient:
        # Longer than the time limits that each order and cart have.
        return httpx.AsyncClient(base_url=f"http://api-{sandbox_id}:8000", timeout=10)

    async with visit() as shop, asyncio.TaskGroup() as group:
        work = [
            group.create_task(watch(Customer(visit), limits, show)),
            group.create_task(send_traffic(shop, limits.leak_carts_per_s)),
        ]
        for number in (signal.SIGTERM, signal.SIGINT):
            asyncio.get_running_loop().add_signal_handler(
                number, lambda: [task.cancel() for task in work]
            )


if __name__ == "__main__":
    with suppress(asyncio.CancelledError):
        asyncio.run(main(sys.argv[1], HealthLimits.model_validate_json(sys.argv[2])))
