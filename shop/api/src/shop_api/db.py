"""Database pools and queries.

Checkout has its own pool. When `orders` is locked, waiting checkouts use up only
their own connections, so visitors can still browse.
"""

from dataclasses import dataclass
from uuid import UUID

import psycopg
from psycopg import AsyncConnection, sql
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from shop_api.settings import Settings

# A caller waits at most this long for a free connection. For checkout, this plus the
# statement timeout stays under the 3 s that test orders wait.
BROWSE_WAIT_SECONDS = 2.0
CHECKOUT_WAIT_SECONDS = 0.4

# The pool waits longer between each attempt to reconnect. Giving up early and starting
# again on the next request keeps recovery quick after a long outage.
RECONNECT_SECONDS = 5.0


class CartNotFoundError(Exception):
    pass


class UnknownProductError(Exception):
    pass


@dataclass(frozen=True)
class Pools:
    browse: AsyncConnectionPool
    checkout: AsyncConnectionPool

    @classmethod
    def create(cls, settings: Settings) -> Pools:
        def pool(name: str, wait: float, options: str = "") -> AsyncConnectionPool:
            return AsyncConnectionPool(
                kwargs={"application_name": "shop-api", "options": options, "connect_timeout": 3},
                min_size=settings.pool_size,
                max_size=settings.pool_size,
                timeout=wait,
                reconnect_timeout=RECONNECT_SECONDS,
                # Replaces connections that died, for example after a database restart.
                check=AsyncConnectionPool.check_connection,
                name=name,
                open=False,
            )

        limit = f"-c statement_timeout={settings.checkout_timeout_ms}"
        return cls(
            browse=pool("browse", BROWSE_WAIT_SECONDS),
            checkout=pool("checkout", CHECKOUT_WAIT_SECONDS, limit),
        )

    async def open(self) -> None:
        await self.browse.open()
        await self.checkout.open()

    async def close(self) -> None:
        await self.browse.close(timeout=1)
        await self.checkout.close(timeout=1)


async def list_products(conn: AsyncConnection) -> list[dict[str, object]]:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute("SELECT id, name, price_paise FROM products ORDER BY id")
        return await cur.fetchall()


async def flag_is_on(conn: AsyncConnection, name: str) -> bool:
    cur = await conn.execute("SELECT enabled FROM feature_flags WHERE name = %s", (name,))
    row = await cur.fetchone()
    return row is not None and bool(row[0])


async def create_cart(conn: AsyncConnection, items: list[tuple[int, int]]) -> UUID:
    async with conn.transaction(), conn.cursor() as cur:
        await cur.execute("INSERT INTO carts DEFAULT VALUES RETURNING id")
        row = await cur.fetchone()
        assert row is not None  # noqa: S101 - INSERT ... RETURNING always gives a row
        cart_id: UUID = row[0]
        try:
            await cur.executemany(
                "INSERT INTO cart_items (cart_id, product_id, qty) VALUES (%s, %s, %s)",
                [(cart_id, product_id, qty) for product_id, qty in items],
            )
        except psycopg.errors.ForeignKeyViolation as error:
            raise UnknownProductError from error
        return cart_id


async def place_order(conn: AsyncConnection, cart_id: UUID, amount_column: str) -> tuple[int, int]:
    """Turn a cart into an order. The cart is removed, so it cannot be ordered twice."""
    async with conn.transaction(), conn.cursor() as cur:
        await cur.execute("SELECT 1 FROM carts WHERE id = %s FOR UPDATE", (cart_id,))
        if await cur.fetchone() is None:
            raise CartNotFoundError
        try:
            await cur.execute(
                sql.SQL("""INSERT INTO orders (cart_id, {amount})
                   SELECT i.cart_id, sum(i.qty * p.price_paise)
                   FROM cart_items i JOIN products p ON p.id = i.product_id
                   WHERE i.cart_id = %s
                   GROUP BY i.cart_id
                   RETURNING id, {amount}""").format(amount=sql.Identifier(amount_column)),
                (cart_id,),
            )
        except psycopg.Error as error:
            error.add_note("while adding a row to orders")
            raise
        row = await cur.fetchone()
        assert row is not None  # noqa: S101 - a cart always has at least one item
        await cur.execute("DELETE FROM carts WHERE id = %s", (cart_id,))
        return row[0], row[1]
