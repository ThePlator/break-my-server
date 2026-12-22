"""Runs the real shop API image against the real shop database."""

import json
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from uuid import uuid4

import httpx
import pytest

from bms_testing import ROOT, Container, ShopDb, container, docker, network, shop_db

IMAGE = "bms-shop-api:test"


@contextmanager
def shop_api(net: str, db: ShopDb, *args: str) -> Iterator[Container]:
    with container(
        "shop-api",
        *("--read-only", "--cpus", "0.5", "--network", net, "--publish", "127.0.0.1::8000"),
        *("--env", f"PGHOST={db.container.name}", "--env", "PGDATABASE=shop"),
        *("--env", "PGUSER=shop_app", "--env", f"PGPASSWORD={db.passwords['shop_app']}"),
        *args,
        IMAGE,
    ) as running:
        yield running


def client(api: Container) -> httpx.Client:
    return httpx.Client(base_url=f"http://127.0.0.1:{api.port(8000)}", timeout=6)


@pytest.fixture(scope="module")
def net() -> Iterator[str]:
    docker("build", "--quiet", "--tag", IMAGE, "--file", "shop/api/Dockerfile", str(ROOT))
    with network() as name:
        yield name


@pytest.fixture(scope="module")
def db(net: str) -> Iterator[ShopDb]:
    with shop_db(net) as running:
        yield running


@pytest.fixture(scope="module")
def api(net: str, db: ShopDb) -> Iterator[Container]:
    with shop_api(net, db, "--env", "SHOP_STARTUP_SECONDS=0") as running:
        running.wait_healthy(20)
        yield running


@pytest.fixture
def shop(api: Container) -> Iterator[httpx.Client]:
    with client(api) as connected:
        yield connected


def new_cart(shop: httpx.Client) -> str:
    reply = shop.post("/carts", json={"items": [{"product_id": 1, "qty": 2}]})
    assert reply.status_code == 201
    cart_id: str = reply.json()["cart_id"]
    return cart_id


def code(reply: httpx.Response) -> tuple[int, str]:
    body = reply.json()["error"]
    assert set(body) == {"code", "message"}
    return reply.status_code, body["code"]


def test_customer_can_browse_and_order(shop: httpx.Client, db: ShopDb) -> None:
    products = {p["id"]: p["price_paise"] for p in shop.get("/products").json()}
    assert len(products) == 12

    items = [{"product_id": 1, "qty": 2}, {"product_id": 8, "qty": 1}]
    cart_id = shop.post("/carts", json={"items": items}).json()["cart_id"]
    reply = shop.post("/checkout", json={"cart_id": cart_id})

    assert reply.status_code == 200
    order = reply.json()
    assert order["amount_paise"] == 2 * products[1] + products[8]
    with db.connect("shop_app") as conn:
        saved = conn.execute(
            "SELECT amount_paise FROM orders WHERE id = %s", (order["order_id"],)
        ).fetchone()
    assert saved == (order["amount_paise"],)


def test_a_cart_is_ordered_only_once(shop: httpx.Client) -> None:
    cart = {"cart_id": new_cart(shop)}
    with ThreadPoolExecutor(4) as pool:
        replies = list(pool.map(lambda _: shop.post("/checkout", json=cart), range(4)))
    assert sorted(r.status_code for r in replies) == [200, 404, 404, 404]


@pytest.mark.parametrize(
    "items",
    [
        [],
        [{"product_id": 1, "qty": 0}],
        [{"product_id": 1, "qty": 11}],
        [{"product_id": 1, "qty": 1}, {"product_id": 1, "qty": 1}],
        [{"product_id": 2**40, "qty": 1}],
    ],
)
def test_bad_carts_are_refused(shop: httpx.Client, items: list[dict[str, int]]) -> None:
    assert code(shop.post("/carts", json={"items": items})) == (422, "invalid_request")


def test_other_refusals_use_the_same_error_shape(shop: httpx.Client) -> None:
    missing = shop.post("/carts", json={"items": [{"product_id": 999, "qty": 1}]})
    assert code(missing) == (422, "unknown_product")
    assert code(shop.post("/checkout", json={"cart_id": str(uuid4())})) == (404, "cart_not_found")
    assert code(shop.get("/nothing-here")) == (404, "not_found")
    assert code(shop.delete("/products")) == (405, "http_error")


def test_blocked_checkout_fails_in_time_while_browsing_works(
    shop: httpx.Client, api: Container, db: ShopDb
) -> None:
    carts = [new_cart(shop) for _ in range(8)]  # more than the checkout pool holds

    def timed_checkout(cart_id: str) -> tuple[httpx.Response, float]:
        started = time.perf_counter()
        reply = shop.post("/checkout", json={"cart_id": cart_id})
        return reply, time.perf_counter() - started

    with db.connect("shop_app") as blocker, ThreadPoolExecutor(8) as pool:  # noqa: SIM117
        with blocker.transaction():
            blocker.execute("LOCK TABLE orders IN ACCESS EXCLUSIVE MODE")
            waiting = [pool.submit(timed_checkout, cart) for cart in carts]
            time.sleep(1)
            started = time.perf_counter()
            assert shop.get("/products").status_code == 200
            new_cart(shop)
            assert time.perf_counter() - started < 1
            results = [future.result() for future in waiting]

    assert all(code(reply) == (503, "timeout") for reply, _ in results)
    seconds = [taken for _, taken in results]
    assert max(seconds) < 3, "test orders give up after 3 s"
    assert sum(taken >= 2.4 for taken in seconds) == 5, "five wait for the whole statement timeout"
    assert "canceling statement due to statement timeout while adding a row to orders" in api.logs()

    # The lock is gone and the failed cart was kept, so the customer can try again.
    assert shop.post("/checkout", json={"cart_id": carts[0]}).status_code == 200


def test_double_click_on_a_blocked_checkout_fails_in_time(shop: httpx.Client, db: ShopDb) -> None:
    cart = {"cart_id": new_cart(shop)}

    def timed_checkout(delay: float) -> tuple[httpx.Response, float]:
        time.sleep(delay)
        started = time.perf_counter()
        return shop.post("/checkout", json=cart), time.perf_counter() - started

    with db.connect("shop_app") as blocker, ThreadPoolExecutor(2) as pool:  # noqa: SIM117
        with blocker.transaction():
            blocker.execute("LOCK TABLE orders IN ACCESS EXCLUSIVE MODE")
            results = list(pool.map(timed_checkout, [0, 1]))

    assert all(code(reply) == (503, "timeout") for reply, _ in results)
    assert max(taken for _, taken in results) < 3
    assert shop.post("/checkout", json=cart).status_code == 200


def test_frozen_database_does_not_hang_the_shop(shop: httpx.Client, db: ShopDb) -> None:
    cart = {"cart_id": new_cart(shop)}
    docker("pause", db.container.name)
    try:
        for method, path, body in (("GET", "/products", None), ("POST", "/checkout", cart)):
            started = time.perf_counter()
            assert code(shop.request(method, path, json=body)) == (503, "timeout")
            assert time.perf_counter() - started < 3
    finally:
        docker("unpause", db.container.name)
    assert shop.get("/products").status_code == 200


def test_metrics_and_logs(shop: httpx.Client, api: Container) -> None:
    shop.get("/products")
    shop.get("/made-up-path")
    shop.request("MADEUP", "/products")
    metrics = shop.get("/metrics").text
    assert 'shop_http_requests_total{method="GET",route="/products",status="200"}' in metrics
    assert 'route="unmatched"' in metrics
    assert "made-up-path" not in metrics
    assert "MADEUP" not in metrics
    assert "shop_orders_total" in metrics
    assert 'shop_db_connections_in_use{pool="checkout"} 0.0' in metrics

    lines = [json.loads(line) for line in api.logs().splitlines()]
    assert all({"ts", "level", "service", "msg"} <= set(line) for line in lines)
    assert not any("/healthz" in line["msg"] for line in lines)


def test_real_startup_takes_eleven_seconds(net: str, db: ShopDb) -> None:
    started = time.monotonic()
    with shop_api(net, db) as api:
        while time.monotonic() - started < 30:
            try:
                with client(api) as shop:
                    shop.get("/healthz").raise_for_status()
                break
            except httpx.TransportError:
                time.sleep(0.1)
        assert 11 <= time.monotonic() - started < 15


def test_shop_recovers_after_the_database_restarts(
    shop: httpx.Client, db: ShopDb, api: Container
) -> None:
    docker("stop", "--time", "5", db.container.name)
    assert shop.get("/healthz").status_code == 200
    assert shop.get("/products").status_code == 503
    docker("start", db.container.name)
    db.container.wait_healthy()

    # Dead connections are found when they are next used, so the first tries may fail.
    started = time.monotonic()
    cart_id = None
    while cart_id is None or shop.post("/checkout", json={"cart_id": cart_id}).status_code != 200:
        assert time.monotonic() - started < 10, api.logs()
        time.sleep(0.2)
        reply = shop.post("/carts", json={"items": [{"product_id": 1, "qty": 1}]})
        cart_id = reply.json().get("cart_id")


def test_stops_quickly(api: Container) -> None:
    started = time.monotonic()
    docker("stop", "--time", "10", api.name)
    assert time.monotonic() - started < 4
