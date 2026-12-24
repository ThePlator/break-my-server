"""Runs inside the injector container, on the sandbox's own network.

inject <disaster> <sandbox id>   stays, because the lock lasts only as long as its session
reset <sandbox id>
"""

import asyncio
import os
import signal
import sys

from bms_disasters.faults import DISASTERS, reset
from bms_disasters.shop import Shop

INJECTED = "injected"
INJECT_SECONDS = 30


async def inject(shop: Shop, disaster: str) -> None:
    stop = asyncio.Event()
    asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, stop.set)
    async with asyncio.timeout(INJECT_SECONDS):
        lock = await DISASTERS[disaster](shop)
    print(INJECTED, flush=True)
    # The lock is taken once. If the agent ends that session, it stays gone.
    await stop.wait()
    if lock:
        await lock.close()


async def main(command: str, *args: str) -> None:
    password = os.environ["SHOP_APP_PASSWORD"]
    if command == "inject":
        disaster, sandbox_id = args
        await inject(Shop.open(sandbox_id, password), disaster)
    else:
        await reset(Shop.open(args[0], password))


if __name__ == "__main__":
    asyncio.run(main(*sys.argv[1:]))
