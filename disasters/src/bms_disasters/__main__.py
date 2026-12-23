"""Runs inside the injector container, on the sandbox's own network.

inject <disaster> <sandbox id> <carts per second>   stays, and sends shop traffic
reset <sandbox id>
"""

import asyncio
import os
import signal
import sys
from contextlib import suppress

import httpx

from bms_disasters.faults import DISASTERS, reset
from bms_disasters.shop import Shop

INJECTED = "injected"
INJECT_SECONDS = 30


async def send_traffic(shop: Shop, carts_per_s: float) -> None:
    """Runs in every disaster, so it says nothing about which one it is."""

    async def one_cart() -> None:
        with suppress(httpx.HTTPError):  # the shop is often down, that is the point
            await shop.add_cart()

    async with asyncio.TaskGroup() as group:
        while True:
            group.create_task(one_cart())
            await asyncio.sleep(1 / carts_per_s)


async def inject(shop: Shop, disaster: str, carts_per_s: float) -> None:
    stop = asyncio.Event()
    asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, stop.set)
    async with asyncio.timeout(INJECT_SECONDS):
        lock = await DISASTERS[disaster](shop)
    print(INJECTED, flush=True)
    # The lock is taken once. If the agent ends that session, it stays gone.
    traffic = asyncio.create_task(send_traffic(shop, carts_per_s))
    await stop.wait()
    traffic.cancel()
    if lock:
        await lock.close()


async def main(command: str, *args: str) -> None:
    password = os.environ["SHOP_APP_PASSWORD"]
    if command == "inject":
        disaster, sandbox_id, carts_per_s = args
        await inject(Shop.open(sandbox_id, password), disaster, float(carts_per_s))
    else:
        await reset(Shop.open(args[0], password))


if __name__ == "__main__":
    asyncio.run(main(*sys.argv[1:]))
