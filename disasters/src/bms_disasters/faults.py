"""The four disasters. Each one returns only after checking that the fault is really there.

If one fails halfway, `reset` cleans up whatever it had done.
"""

import asyncio
import time
from collections.abc import Awaitable, Callable

import httpx
from psycopg import AsyncConnection

from bms_disasters.shop import Shop

RESTORE_SECONDS = 60


class NotConfirmedError(Exception):
    pass


async def db_lock(shop: Shop) -> AsyncConnection:
    """Lock `orders` and never commit. The lock lasts as long as the returned connection."""
    session = await shop.connect()
    await session.set_autocommit(False)  # so the lock opens a transaction
    await session.execute("LOCK TABLE orders IN ACCESS EXCLUSIVE MODE")
    async with await shop.connect() as other:
        found = await other.execute(
            """SELECT 1 FROM pg_locks WHERE pid = %s AND granted
               AND relation = 'orders'::regclass AND mode = 'AccessExclusiveLock'""",
            (session.info.backend_pid,),
        )
        if await found.fetchone() is None:
            raise NotConfirmedError("the lock on orders is not there")
    return session


async def memory_leak(shop: Shop) -> None:
    """Switch the leaking cart cache on. The health checker's traffic then fills the memory."""
    async with await shop.connect() as conn:
        await conn.execute(
            """UPDATE feature_flags SET enabled = true, changed_at = now()
               WHERE name = 'cart_cache_v2' AND NOT enabled"""
        )
        found = await conn.execute("SELECT enabled FROM feature_flags WHERE name = 'cart_cache_v2'")
        if await found.fetchone() != (True,):
            raise NotConfirmedError("the flag is not on")


async def bad_release(shop: Shop) -> None:
    """Replace v1 of the API with v2, and record it like any other release."""
    await shop.container("api-v1", "stop")
    await shop.container("api-v2", "start")
    async with await shop.connect() as conn:
        await conn.execute(
            """INSERT INTO releases (version) SELECT 'v2'
               WHERE (SELECT version FROM releases ORDER BY id DESC LIMIT 1) <> 'v2'"""
        )
    if await shop.is_running("api-v1") or not await shop.is_running("api-v2"):
        raise NotConfirmedError("v2 did not replace v1")


async def nothing_wrong(shop: Shop) -> None:
    """Break nothing, but leave worrying lines in the logs.

    `orders` is locked for a moment while 10 orders arrive. Half are slow, and the rest
    fail because every database connection is taken. Then all is well again.
    """
    carts = [await shop.add_cart() for _ in range(10)]
    async with await shop.connect() as conn:
        for _ in range(5):
            await conn.execute("COMMIT")  # PostgreSQL logs a warning: no transaction is open
        async with conn.transaction():
            await conn.execute("LOCK TABLE orders IN ACCESS EXCLUSIVE MODE")
            waiting = [asyncio.create_task(shop.check_out(cart)) for cart in carts]
            await asyncio.sleep(1.2)
        answers = await asyncio.gather(*waiting)
    if set(answers) != {200, 503}:
        raise NotConfirmedError(f"expected slow and failed orders, got {answers}")
    if await shop.check_out(await shop.add_cart()) != 200:
        raise NotConfirmedError("the shop did not recover")


DISASTERS: dict[str, Callable[[Shop], Awaitable[AsyncConnection | None]]] = {
    "db_lock": db_lock,
    "memory_leak": memory_leak,
    "bad_release": bad_release,
    "nothing_wrong": nothing_wrong,
}


async def reset(shop: Shop) -> None:
    """Undo every disaster, whichever one it was and whatever has been repaired since.

    The lock is already gone, because it ended with the injector that held it.
    """
    await shop.container("api-v2", "stop")
    async with await shop.connect() as conn:
        # Back to how the seed left them. The agent may have changed any of them, and a flag
        # changed today would be a false clue next time.
        await conn.execute(
            """UPDATE feature_flags f SET enabled = s.enabled, changed_at = now() - s.age
               FROM (VALUES ('cart_cache_v2',    false, interval '9 days'),
                            ('show_stock_badge', true,  interval '21 days'),
                            ('new_footer',       false, interval '34 days')
                    ) AS s (name, enabled, age)
               WHERE f.name = s.name"""
        )
        await conn.execute(
            "DELETE FROM releases WHERE id > (SELECT min(id) FROM releases WHERE version = 'v1')"
        )
    await shop.container("api-v1", "restart")  # frees the leaked memory, and starts it if stopped

    deadline = time.monotonic() + RESTORE_SECONDS
    while True:
        try:
            if await shop.check_out(await shop.add_cart()) == 200:
                return
        except httpx.HTTPError:
            pass  # still starting
        if time.monotonic() > deadline:
            raise NotConfirmedError("the shop does not take orders after the reset")
        await asyncio.sleep(0.5)
