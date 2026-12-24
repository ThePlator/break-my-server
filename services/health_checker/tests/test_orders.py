"""One test order against a made-up shop, and the timing of many."""

import asyncio
import json
from collections.abc import Callable, Coroutine
from contextlib import suppress
from itertools import pairwise
from pathlib import Path

import httpx
import pytest

from bms_common.health import Check
from bms_common.limits import load_limits
from bms_health_checker.orders import Customer, send_traffic, watch

LIMITS = load_limits(Path(__file__).parents[3] / "config/limits.yaml").health
CART = "7d0c4a52-59a0-4b0e-8a4e-0d2f3f6f0d11"


class Shop:
    """Works, unless a test replaces one of its answers."""

    def __init__(self) -> None:
        self.orders = 0
        self.visits = 0
        self.delay = 0.0
        self.replies: dict[str, Callable[[], httpx.Response]] = {}

    async def answer(self, request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(self.delay)
        path = request.url.path
        if path in self.replies:
            return self.replies[path]()
        if path == "/products":
            return httpx.Response(200, json=[{"id": 3, "name": "Tumbler", "price_paise": 59900}])
        if path == "/carts":
            assert json.loads(request.content) == {"items": [{"product_id": 3, "qty": 1}]}
            return httpx.Response(201, json={"cart_id": CART})
        assert json.loads(request.content) == {"cart_id": CART}
        self.orders += 1
        return httpx.Response(200, json={"order_id": self.orders, "amount_paise": 59900})

    def visit(self) -> httpx.AsyncClient:
        self.visits += 1
        transport = httpx.MockTransport(self.answer)
        return httpx.AsyncClient(base_url="http://shop", transport=transport)


def broken(error: type[httpx.TransportError]) -> Callable[[], httpx.Response]:
    def fail() -> httpx.Response:
        raise error("no")

    return fail


def test_orders_pass_and_each_one_is_a_new_visit() -> None:
    shop = Shop()
    customer = Customer(shop.visit)

    async def twice() -> list[Check]:
        return [await customer.check(3), await customer.check(3)]

    checks = asyncio.run(twice())
    assert [(check.passed, check.error) for check in checks] == [(True, None)] * 2
    assert shop.orders == shop.visits == 2


@pytest.mark.parametrize(
    ("path", "reply", "error"),
    [
        ("/checkout", lambda: httpx.Response(500, text="x" * 300), "http 500: " + "x" * 200),
        ("/carts", lambda: httpx.Response(503, text="busy"), "http 503: busy"),
        ("/products", lambda: httpx.Response(502, text="bad"), "http 502: bad"),
        ("/checkout", broken(httpx.ConnectError), "connection refused"),
        ("/checkout", broken(httpx.ReadError), "connection lost"),
        ("/checkout", broken(httpx.RemoteProtocolError), "connection lost"),
        (
            "/checkout",
            lambda: httpx.Response(200, json={"order_id": 1, "amount_paise": 59800}),
            "wrong total",
        ),
        (
            "/checkout",
            lambda: httpx.Response(200, json={"order_id": 0, "amount_paise": 59900}),
            "wrong order number",
        ),
        ("/checkout", lambda: httpx.Response(200, text="<html>"), "unreadable reply"),
        ("/products", lambda: httpx.Response(200, json=[]), "unreadable reply"),
    ],
)
def test_failures(path: str, reply: Callable[[], httpx.Response], error: str) -> None:
    shop = Shop()
    shop.replies[path] = reply
    check = asyncio.run(Customer(shop.visit).check(3))
    assert (check.passed, check.error) == (False, error)


def test_an_order_number_must_be_new() -> None:
    shop = Shop()
    customer = Customer(shop.visit)

    async def twice() -> list[Check]:
        first = await customer.check(3)
        shop.orders = 0
        return [first, await customer.check(3)]

    assert [check.error for check in asyncio.run(twice())] == [None, "wrong order number"]


def test_the_time_limit_covers_the_whole_order() -> None:
    shop = Shop()
    shop.delay = 0.08  # each of the three requests is fast enough on its own
    check = asyncio.run(Customer(shop.visit).check(0.2))
    assert check.error == "timeout"
    assert 190 <= check.latency_ms < 300


async def run_for(seconds: float, work: Coroutine[None, None, None]) -> None:
    with suppress(TimeoutError):
        await asyncio.wait_for(work, seconds)


@pytest.mark.parametrize("delay", [0, 0.04, 1])
def test_orders_are_evenly_spaced_and_never_overlap(delay: float) -> None:
    """The real 5 s and 3 s, made ten times shorter. `delay` is fast, slow, and never."""
    limits = LIMITS.model_copy(update={"order_interval_s": 0.5, "order_timeout_s": 0.3})
    shop = Shop()
    shop.delay = delay
    checks: list[Check] = []

    async def five_orders() -> None:
        done = asyncio.Event()

        def save(check: Check) -> None:
            checks.append(check)
            if len(checks) == 5:
                done.set()

        watching = asyncio.create_task(watch(Customer(shop.visit), limits, save))
        await asyncio.wait_for(done.wait(), 10)
        watching.cancel()

    asyncio.run(five_orders())
    assert all(check.passed is (delay < 1) for check in checks)
    for before, check in pairwise(checks):
        gap = (check.ts - before.ts).total_seconds()
        assert 0.4 < gap < 0.6
        assert gap * 1000 > before.latency_ms


def test_traffic_goes_on_while_the_shop_is_down() -> None:
    shop = Shop()
    carts = 0

    def refuse() -> httpx.Response:
        nonlocal carts
        carts += 1
        raise httpx.ConnectError("no")

    shop.replies["/carts"] = refuse

    asyncio.run(run_for(1, send_traffic(shop.visit(), 50)))
    assert 35 < carts <= 51
    assert shop.orders == 0
