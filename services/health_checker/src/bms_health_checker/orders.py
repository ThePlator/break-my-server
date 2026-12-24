"""Test orders, placed the way a customer would."""

import asyncio
import secrets
from collections.abc import Callable
from datetime import UTC, datetime

import httpx
from pydantic import BaseModel, TypeAdapter

from bms_common.health import Check
from bms_common.limits import HealthLimits


class Product(BaseModel):
    id: int
    price_paise: int


class Cart(BaseModel):
    cart_id: str


class Order(BaseModel):
    order_id: int
    amount_paise: int


PRODUCTS = TypeAdapter(list[Product])


class OrderError(Exception):
    pass


class Customer:
    """Orders one product at a time.

    Errors reach the agent in the alert, so they say only what a customer would see.
    """

    def __init__(self, visit: Callable[[], httpx.AsyncClient]) -> None:
        self.visit = visit
        self.products: list[Product] = []
        self.last_order = 0

    async def place_order(self) -> None:
        # Like a new customer each time. A connection kept from before a restart is dead, and
        # would fail an order in a shop that works.
        async with self.visit() as shop:
            if not self.products:  # prices never change, so they are read once
                self.products = PRODUCTS.validate_json(await self._send(shop, "GET", "/products"))
            product = secrets.choice(self.products)
            items = [{"product_id": product.id, "qty": 1}]
            cart = Cart.model_validate_json(
                await self._send(shop, "POST", "/carts", {"items": items})
            )
            order = Order.model_validate_json(
                await self._send(shop, "POST", "/checkout", cart.model_dump())
            )
        if order.amount_paise != product.price_paise:
            raise OrderError("wrong total")
        if order.order_id <= self.last_order:
            raise OrderError("wrong order number")
        self.last_order = order.order_id

    async def _send(
        self, shop: httpx.AsyncClient, method: str, path: str, body: object = None
    ) -> bytes:
        reply = await shop.request(method, path, json=body)
        if not reply.is_success:
            raise OrderError(f"http {reply.status_code}: {reply.text[:200]}")
        return reply.content

    async def check(self, timeout_s: float) -> Check:
        """Place one order. The time limit covers all of it, not each request."""
        loop = asyncio.get_running_loop()
        ts, start = datetime.now(UTC), loop.time()
        error = None
        try:
            async with asyncio.timeout(timeout_s):
                await self.place_order()
        except TimeoutError:
            error = "timeout"
        except httpx.ConnectError:
            error = "connection refused"
        except httpx.TransportError:
            error = "connection lost"
        except OrderError as failed:
            error = str(failed)
        except ValueError, IndexError:
            error = "unreadable reply"
        latency_ms = round((loop.time() - start) * 1000)
        return Check(ts=ts, passed=error is None, latency_ms=latency_ms, error=error)


async def watch(customer: Customer, limits: HealthLimits, save: Callable[[Check], None]) -> None:
    """Place an order every 5 s, one after the other, until cancelled."""
    loop = asyncio.get_running_loop()
    next_tick = loop.time()
    while True:
        save(await customer.check(limits.order_timeout_s))
        # After a long pause, such as a sleeping laptop, missed orders are not caught up.
        next_tick = max(next_tick + limits.order_interval_s, loop.time())
        await asyncio.sleep(next_tick - loop.time())


async def send_traffic(shop: httpx.AsyncClient, carts_per_s: float) -> None:
    """Fill carts without ordering. This is what fills the memory during the leak.

    It runs in every watch, so it says nothing about which disaster was chosen.
    """

    async def one_cart() -> None:
        try:
            async with asyncio.timeout(3):
                await shop.post("/carts", json={"items": [{"product_id": 1, "qty": 1}]})
        except TimeoutError, httpx.HTTPError:
            pass  # the shop is often down, that is the point

    async with asyncio.TaskGroup() as group:
        while True:
            group.create_task(one_cart())
            await asyncio.sleep(1 / carts_per_s)
