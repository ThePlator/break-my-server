"""The stuck database, and the control case where nothing is broken."""

import json
import time

import pytest
from disasters.tests.conftest import Broken

from bms_common.ids import new_run_id


def test_stuck_database(shop: Broken) -> None:
    before = shop.state()
    run = new_run_id()
    shop.inject("db_lock", run)
    session = shop.locks()
    assert session.isdigit()
    assert shop.order() == 503
    assert len(shop.web.get("/products").json()) == 12, "browsing still works"
    assert 7 < shop.carts_per_second() < 12

    # Apart from what it is doing, the session is just like the shop's own.
    looks = """SELECT DISTINCT usename, datname, application_name, backend_type
               FROM pg_stat_activity WHERE usename = 'shop_app' OR pid = """
    assert shop.box.sql(looks + session) == "shop_app|shop|shop-api|client backend"
    doing = f"SELECT state, query FROM pg_stat_activity WHERE pid = {session}"
    assert shop.box.sql(doing).startswith("idle in transaction|LOCK TABLE orders")

    shop.inject("db_lock", run)
    assert shop.locks() == session, "the second call must not lock again"
    other = shop.command("inject", "bad_release", shop.box.id)
    assert other.returncode == 1
    assert "already broken" in other.stderr

    # The correct fix. A late repeat of the same run must not undo it.
    assert shop.box.sql(f"SELECT pg_terminate_backend({session})") == "t"
    assert shop.order() == 200
    shop.inject("db_lock", run)
    assert shop.locks() == ""
    assert shop.order() == 200

    shop.reset()
    assert shop.state() == before


def test_reset_releases_a_lock_that_is_still_held(shop: Broken) -> None:
    before = shop.state()
    shop.inject("db_lock", new_run_id())
    assert shop.locks()
    shop.reset()
    assert shop.state() == before
    assert shop.order() == 200


def test_nothing_wrong_leaves_only_noise(shop: Broken) -> None:
    before = shop.state()
    started = shop.box.inspect("api-v1")["State"]["StartedAt"]
    run = new_run_id()
    since = str(int(time.time()))
    shop.inject("nothing_wrong", run)
    assert {**shop.state(), "injector": ""} == before
    assert shop.box.inspect("api-v1")["State"]["StartedAt"] == started
    assert shop.order() == 200
    assert 7 < shop.carts_per_second() < 12

    lines = [json.loads(line) for line in shop.box["api-v1"].logs(since).splitlines()]
    assert sum(line["level"] == "error" for line in lines) >= 5
    assert "WARNING:  there is no transaction in progress" in shop.box["db"].logs(since)

    orders = shop.box.sql("SELECT count(*) FROM orders")
    shop.inject("nothing_wrong", run)
    assert shop.box.sql("SELECT count(*) FROM orders") == orders, "the noise is made once"
    shop.reset()
    assert shop.state() == before


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (("inject", "db_lock", "nobody"), "There is no sandbox nobody"),
        (("reset", "nobody"), "There is no sandbox nobody"),
        (("inject", "db_lock", "../../"), "a sandbox ID is"),
        (("inject", "db_lock", "nobody", "--run", "x"), "a run ID is"),
        (("inject", "fire", "nobody"), "invalid choice"),
    ],
)
def test_wrong_arguments_are_refused(shop: Broken, arguments: list[str], message: str) -> None:
    done = shop.command(*arguments)
    assert done.returncode != 0
    assert message in done.stderr
    assert "Traceback" not in done.stderr
