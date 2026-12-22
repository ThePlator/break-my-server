"""The two faults that live inside the shop API: the memory leak and the bad release."""

import json
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest

from bms_testing import Container, ShopDb, docker, shop_api, shop_api_image

MB = 1_000_000
CART = {"items": [{"product_id": 1, "qty": 2}]}
QUICK_START = ("--env", "SHOP_STARTUP_SECONDS=0")


def client(api: Container) -> httpx.Client:
    return httpx.Client(base_url=f"http://127.0.0.1:{api.port(8000)}", timeout=6)


def memory(api: Container) -> int:
    """Memory the program itself holds. The cgroup's own numbers can be seconds old."""
    line = docker("exec", api.name, "grep", "RssAnon", "/proc/1/status")
    return int(line.split()[1]) * 1024


def set_leak(db: ShopDb, *, enabled: bool) -> None:
    with db.connect("shop_ops") as conn:
        conn.execute(
            "UPDATE feature_flags SET enabled = %s, changed_at = now() WHERE name = %s",
            (enabled, "cart_cache_v2"),
        )
    time.sleep(3)  # the API reads the flag every 2 s


def growth(api: Container, carts: int = 150) -> int:
    """How much the API's memory grows while it creates this many carts."""
    before = memory(api)
    with client(api) as shop, ThreadPoolExecutor(5) as pool:
        replies = list(pool.map(lambda _: shop.post("/carts", json=CART).status_code, range(carts)))
    assert replies == [201] * carts
    return memory(api) - before


def restart_database(api: Container, db: ShopDb) -> None:
    docker("restart", "--time", "5", db.container.name)
    db.container.wait_healthy()
    # The API drops its dead connections as it meets them, so the first tries may fail.
    deadline = time.monotonic() + 15
    passed = 0
    with client(api) as shop:
        while passed < 10:
            assert time.monotonic() < deadline, api.logs()
            passed = passed + 1 if shop.post("/carts", json=CART).status_code == 201 else 0


@pytest.fixture
def leak_off_afterwards(db: ShopDb) -> Iterator[None]:
    yield
    set_leak(db, enabled=False)


@pytest.mark.usefixtures("leak_off_afterwards")
def test_leak_follows_the_flag_and_a_restart_frees_it(net: str, db: ShopDb) -> None:
    with shop_api(net, db, *QUICK_START) as api:
        api.wait_healthy(20)
        growth(api)  # warm up, so the first requests' own memory is not counted
        fresh = memory(api)
        assert growth(api) < 5 * MB

        restart_database(api, db)  # the API must keep following the flag after this
        set_leak(db, enabled=True)
        assert 38 * MB < growth(api) < 46 * MB  # 150 carts of 270 kB are 40.5 MB

        set_leak(db, enabled=False)
        assert growth(api) < 5 * MB
        assert memory(api) > fresh + 35 * MB, "turning the flag off must not free the memory"

        docker("restart", "--time", "5", api.name)
        api.wait_healthy(20)
        assert memory(api) < fresh + 5 * MB


@pytest.mark.usefixtures("leak_off_afterwards")
def test_leak_crashes_the_api_again_after_a_restart(net: str, db: ShopDb) -> None:
    """Only restarting is not a fix: the flag is read again and memory fills up again."""
    set_leak(db, enabled=True)
    fast = ("--env", "SHOP_LEAK_BYTES_PER_CART=5000000", "--restart", "unless-stopped")
    with shop_api(net, db, *QUICK_START, *fast) as api:
        for crashes in (1, 2):
            deadline = time.monotonic() + 30
            while int(docker("inspect", "--format", "{{.RestartCount}}", api.name)) < crashes:
                assert time.monotonic() < deadline, api.logs()
                try:
                    with client(api) as shop:
                        for _ in range(20):
                            shop.post("/carts", json=CART)
                except httpx.TransportError, IndexError, RuntimeError:  # down or restarting
                    time.sleep(0.2)


def test_v2_fails_only_at_checkout(net: str, db: ShopDb) -> None:
    with shop_api(net, db, *QUICK_START, version="v2") as api:
        api.wait_healthy(20)
        with client(api) as shop:
            assert len(shop.get("/products").json()) == 12
            reply = shop.post("/carts", json=CART)
            assert reply.status_code == 201
            order = shop.post("/checkout", json=reply.json())

        assert order.status_code == 500
        error = {"code": "internal", "message": "Something went wrong."}
        assert order.json() == {"error": error}, "customers never see the database message"
        messages = [json.loads(line)["msg"] for line in api.logs().splitlines()]
        assert any(
            'column "total_paise" of relation "orders" does not exist' in m for m in messages
        )


def test_v2_is_the_same_build_as_v1() -> None:
    def details(version: str) -> tuple[list[str], list[str]]:
        image = json.loads(docker("image", "inspect", shop_api_image(version)))[0]
        return image["RootFS"]["Layers"], image["Config"]["Env"]

    v1_files, v1_env = details("v1")
    v2_files, v2_env = details("v2")
    assert v1_files == v2_files
    assert set(v1_env) ^ set(v2_env) == {"SHOP_VERSION=v1", "SHOP_VERSION=v2"}
