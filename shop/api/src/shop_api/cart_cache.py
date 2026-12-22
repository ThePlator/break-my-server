"""The memory leak that visitors can switch on.

While the `cart_cache_v2` flag is on, every new cart adds data that is never removed.
Turning the flag off stops the growth, but only a restart frees the memory.
"""

import asyncio
import os
from contextlib import suppress

import psycopg
from psycopg_pool import AsyncConnectionPool

from shop_api import db
from shop_api.settings import Settings


class CartCache:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._enabled = False
        self._entries: list[bytes] = []

    async def follow_flag(self, pool: AsyncConnectionPool) -> None:
        while True:
            # If the database is away, keep the last known value and try again.
            with suppress(psycopg.Error):
                async with pool.connection() as conn:
                    self._enabled = await db.flag_is_on(conn, "cart_cache_v2")
            await asyncio.sleep(self._settings.flag_check_seconds)

    def add_cart(self) -> None:
        if self._enabled:
            self._entries.append(os.urandom(self._settings.leak_bytes_per_cart))
