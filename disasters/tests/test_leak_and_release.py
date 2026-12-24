"""The memory leak and the bad release."""

import time
from concurrent.futures import ThreadPoolExecutor

from disasters.tests.conftest import Broken

from bms_common.ids import new_run_id
from bms_testing import checker, docker, sandbox_script

MB = 1_000_000


def memory(shop: Broken) -> int:
    line = docker("exec", shop.box["api-v1"].name, "grep", "RssAnon", "/proc/1/status")
    return int(line.split()[1]) * 1024


def test_memory_leak(shop: Broken) -> None:
    before = shop.state()
    fresh = memory(shop)
    run = new_run_id()
    flag = "SELECT enabled, changed_at FROM feature_flags WHERE name = 'cart_cache_v2'"
    shop.inject("memory_leak", run)
    switched_on = shop.box.sql(flag)
    assert switched_on.startswith("t|")

    # 10 carts a second of 270 kB are 2.7 MB a second, once the API has read the flag.
    with checker(shop.box):
        time.sleep(3)
        start = memory(shop)
        time.sleep(8)
        assert 15 * MB < memory(shop) - start < 30 * MB

    shop.inject("memory_leak", run)
    assert shop.box.sql(flag) == switched_on

    shop.reset()
    assert shop.state() == before
    assert memory(shop) < fresh + 10 * MB


def test_bad_release(shop: Broken) -> None:
    before = shop.state()
    run = new_run_id()
    shop.inject("bad_release", run)
    latest = "SELECT id, version, deployed_at FROM releases ORDER BY id DESC LIMIT 1"
    released = shop.box.sql(latest)
    assert released.split("|")[1] == "v2"
    assert not shop.box.inspect("api-v1")["State"]["Running"]
    started = shop.box.inspect("api-v2")["State"]["StartedAt"]

    shop.inject("bad_release", run)
    assert shop.box.sql(latest) == released
    assert shop.box.inspect("api-v2")["State"]["StartedAt"] == started

    shop.box["api-v2"].wait_healthy(30)
    assert shop.order() == 500
    assert "total_paise" in shop.box["api-v2"].logs()
    assert shop.carts_per_second() == 0

    # The correct fix, as the gateway will do it, after a wrong guess about a flag.
    docker("stop", shop.box["api-v2"].name)
    docker("start", shop.box["api-v1"].name)
    shop.box.sql("INSERT INTO releases (version) VALUES ('v1')")
    shop.box.sql("UPDATE feature_flags SET enabled = NOT enabled, changed_at = now()")
    shop.reset()
    assert shop.state() == before
    assert shop.order() == 200


def test_two_calls_at_once_break_it_once(shop: Broken) -> None:
    run = new_run_id()
    with ThreadPoolExecutor() as pool:
        list(pool.map(lambda _: shop.inject("bad_release", run), range(2)))
    assert shop.box.sql("SELECT count(*) FROM releases WHERE version = 'v2'") == "1"


def test_nothing_starts_during_a_reset_or_after_a_failed_one(shop: Broken) -> None:
    docker("pause", shop.box["db"].name)  # the reset cannot finish without the database
    try:
        failed = shop.command("reset", shop.box.id)
        assert failed.returncode == 1
        refused = shop.command("inject", "db_lock", shop.box.id)
        assert refused.returncode == 1
        assert "reset it again" in refused.stderr
    finally:
        docker("unpause", shop.box["db"].name)
    shop.reset()
    assert shop.order() == 200


def test_wiping_a_broken_sandbox_removes_its_injector(shop: Broken) -> None:
    shop.inject("db_lock", new_run_id())
    assert sandbox_script("wipe", shop.box.id).returncode == 0
    assert docker("ps", "-aq", "--filter", f"name={shop.box.id}") == ""
    assert docker("network", "ls", "-q", "--filter", f"name={shop.box.id}") == ""
