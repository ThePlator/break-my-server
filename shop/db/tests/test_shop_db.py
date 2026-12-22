"""Runs the real shop database image, with the limits a sandbox gives it."""

import secrets
import subprocess
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import psycopg
import pytest
from psycopg import errors

IMAGE = "bms-shop-db:test"
CONTEXT = Path(__file__).parents[1]


def docker(*args: str, check: bool = True) -> str:
    done = subprocess.run(["docker", *args], capture_output=True, text=True, check=False)
    if check and done.returncode:
        raise RuntimeError(f"docker {args[0]} failed: {done.stderr}")
    return (done.stdout + done.stderr).strip()


@dataclass
class ShopDb:
    port: int
    passwords: dict[str, str]

    def connect(self, user: str) -> psycopg.Connection:
        return psycopg.connect(
            host="127.0.0.1",
            port=self.port,
            dbname="shop",
            user=user,
            password=self.passwords[user],
            autocommit=True,
            connect_timeout=5,
        )


@pytest.fixture(scope="module")
def image() -> str:
    docker("build", "--quiet", "--tag", IMAGE, str(CONTEXT))
    return IMAGE


@pytest.fixture(scope="module")
def db(image: str) -> Iterator[ShopDb]:
    # Quotes and spaces prove that passwords are escaped.
    passwords = {u: f"it's {secrets.token_hex(8)}" for u in ("postgres", "shop_app", "shop_ops")}
    name = f"bms-test-shop-db-{secrets.token_hex(4)}"
    caps = ["CHOWN", "DAC_OVERRIDE", "FOWNER", "SETGID", "SETUID"]
    try:
        docker(
            *("run", "--detach", "--name", name, "--publish", "127.0.0.1::5432"),
            *("--memory", "256m", "--memory-swap", "256m", "--pids-limit", "128"),
            *("--security-opt", "no-new-privileges:true", "--cap-drop", "ALL"),
            *(f"--cap-add={cap}" for cap in caps),
            *("--env", f"POSTGRES_PASSWORD={passwords['postgres']}"),
            *("--env", f"SHOP_APP_PASSWORD={passwords['shop_app']}"),
            *("--env", f"SHOP_OPS_PASSWORD={passwords['shop_ops']}"),
            image,
        )
        deadline = time.monotonic() + 60
        while docker("inspect", "--format", "{{.State.Health.Status}}", name) != "healthy":
            if time.monotonic() > deadline:
                pytest.fail(f"database did not become healthy:\n{docker('logs', name)}")
            time.sleep(0.5)
        port = int(docker("port", name, "5432/tcp").rsplit(":", 1)[1])
        yield ShopDb(port, passwords)
    finally:
        docker("rm", "--force", "--volumes", name, check=False)


def test_seed(db: ShopDb) -> None:
    with db.connect("shop_ops") as ops, db.connect("shop_app") as app:
        assert app.execute("SELECT count(*) FROM products").fetchone() == (12,)
        flags: dict[str, bool] = dict(
            ops.execute("SELECT name, enabled FROM feature_flags").fetchall()
        )
        assert len(flags) == 3
        assert flags["cart_cache_v2"] is False
        releases = ops.execute("SELECT version FROM releases ORDER BY deployed_at").fetchall()
        assert len(releases) == 3
        assert releases[-1] == ("v1",)


def test_shop_app_can_take_an_order(db: ShopDb) -> None:
    with db.connect("shop_app") as app, app.transaction(force_rollback=True):
        cart = app.execute("INSERT INTO carts DEFAULT VALUES RETURNING id").fetchone()
        assert cart
        app.execute("INSERT INTO cart_items VALUES (%s, 1, 2)", cart)
        order = app.execute(
            """INSERT INTO orders (cart_id, amount_paise)
               SELECT i.cart_id, sum(i.qty * p.price_paise)
               FROM cart_items i JOIN products p ON p.id = i.product_id
               WHERE i.cart_id = %s GROUP BY i.cart_id
               RETURNING amount_paise""",
            cart,
        ).fetchone()
        assert order == (2 * 34900,)


def test_shop_app_is_not_an_administrator(db: ShopDb) -> None:
    with db.connect("shop_app") as app, pytest.raises(errors.InsufficientPrivilege):
        app.execute("CREATE ROLE intruder")


@pytest.mark.parametrize(
    "query",
    [
        "SELECT * FROM orders",
        "SELECT * FROM carts",
        "SELECT * FROM cart_items",
        "DELETE FROM releases",
        "DELETE FROM feature_flags",
        "UPDATE feature_flags SET name = 'x'",
        "INSERT INTO feature_flags (name, enabled) VALUES ('x', true)",
    ],
)
def test_shop_ops_is_refused(db: ShopDb, query: str) -> None:
    with db.connect("shop_ops") as ops, pytest.raises(errors.InsufficientPrivilege):
        ops.execute(query)


def test_shop_ops_can_turn_off_a_flag_and_record_a_release(db: ShopDb) -> None:
    with db.connect("shop_ops") as ops, ops.transaction(force_rollback=True):
        changed = ops.execute(
            "UPDATE feature_flags SET enabled = false, changed_at = now() WHERE name = %s",
            ("cart_cache_v2",),
        )
        assert changed.rowcount == 1
        ops.execute("INSERT INTO releases (version) VALUES ('v1')")


def test_shop_ops_can_find_and_end_the_session_blocking_orders(db: ShopDb) -> None:
    insert = "INSERT INTO orders (cart_id, amount_paise) VALUES (gen_random_uuid(), 100)"
    blocker = db.connect("shop_app")
    try:
        blocker.execute("BEGIN")
        blocker.execute("LOCK TABLE orders IN ACCESS EXCLUSIVE MODE")
        with (
            db.connect("shop_app") as shopper,
            db.connect("shop_ops") as ops,
            ThreadPoolExecutor(1) as pool,
        ):
            waiting = pool.submit(shopper.execute, insert)
            found = None
            deadline = time.monotonic() + 10
            while found is None and time.monotonic() < deadline:
                found = ops.execute(
                    """SELECT b.pid, b.state, b.query
                       FROM pg_stat_activity w
                       CROSS JOIN LATERAL unnest(pg_blocking_pids(w.pid)) AS x(pid)
                       JOIN pg_stat_activity b ON b.pid = x.pid"""
                ).fetchone()
            # Release the shopper even when an assertion below fails.
            ended = ops.execute(
                "SELECT pg_terminate_backend(%s)", (blocker.info.backend_pid,)
            ).fetchone()
            assert waiting.result(timeout=10).rowcount == 1
        assert ended == (True,)
        assert found is not None
        assert found[0] == blocker.info.backend_pid
        assert found[1] == "idle in transaction"
        assert "LOCK TABLE orders" in found[2]
    finally:
        blocker.close()


def test_shop_ops_cannot_end_an_administrator_session(db: ShopDb) -> None:
    with (
        db.connect("postgres") as admin,
        db.connect("shop_ops") as ops,
        pytest.raises(errors.InsufficientPrivilege),
    ):
        ops.execute("SELECT pg_terminate_backend(%s)", (admin.info.backend_pid,))


def test_setup_stops_without_the_shop_passwords(image: str) -> None:
    logs = docker("run", "--rm", "--env", "POSTGRES_PASSWORD=unused", image, check=False)
    assert "SHOP_APP_PASSWORD must be set" in logs
    assert "ready to accept connections" not in logs.rsplit("must be set", 1)[1]
