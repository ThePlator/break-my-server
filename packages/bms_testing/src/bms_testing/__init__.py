"""Helpers that run the real containers in tests."""

import secrets
import subprocess
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

import psycopg

ROOT = Path(__file__).parents[4]
SHOP_DB_IMAGE = "bms-shop-db:test"

# The limits every sandbox container gets (LLD section 5).
LIMITS = (
    *("--memory", "256m", "--memory-swap", "256m", "--pids-limit", "128"),
    *("--security-opt", "no-new-privileges:true", "--cap-drop", "ALL"),
)


def docker(*args: str, check: bool = True) -> str:
    done = subprocess.run(["docker", *args], capture_output=True, text=True, check=False)
    if check and done.returncode:
        raise RuntimeError(f"docker {args[0]} failed: {done.stdout}{done.stderr}")
    return (done.stdout + done.stderr).strip()


@dataclass(frozen=True)
class Container:
    name: str

    def port(self, inside: int) -> int:
        """The local port, which changes when a container restarts."""
        return int(docker("port", self.name, f"{inside}/tcp").splitlines()[0].rsplit(":", 1)[1])

    def logs(self) -> str:
        return docker("logs", self.name)

    def wait_healthy(self, seconds: float = 60) -> None:
        deadline = time.monotonic() + seconds
        while docker("inspect", "--format", "{{.State.Health.Status}}", self.name) != "healthy":
            if time.monotonic() > deadline:
                raise TimeoutError(f"{self.name} is not healthy:\n{self.logs()}")
            time.sleep(0.2)


@contextmanager
def container(name: str, *args: str) -> Iterator[Container]:
    """Run a container with the sandbox limits, and always remove it."""
    full_name = f"bms-test-{name}-{secrets.token_hex(4)}"
    try:
        docker("run", "--detach", "--name", full_name, *LIMITS, *args)
        yield Container(full_name)
    finally:
        docker("rm", "--force", "--volumes", full_name, check=False)


@contextmanager
def network() -> Iterator[str]:
    name = f"bms-test-{secrets.token_hex(4)}"
    docker("network", "create", name)
    try:
        yield name
    finally:
        docker("network", "rm", name, check=False)


@dataclass(frozen=True)
class ShopDb:
    container: Container
    passwords: dict[str, str] = field(repr=False)

    def connect(self, user: str) -> psycopg.Connection:
        return psycopg.connect(
            host="127.0.0.1",
            port=self.container.port(5432),
            dbname="shop",
            user=user,
            password=self.passwords[user],
            autocommit=True,
            connect_timeout=5,
        )


@contextmanager
def shop_db(network: str = "bridge") -> Iterator[ShopDb]:
    """Build and start a seeded shop database."""
    docker("build", "--quiet", "--tag", SHOP_DB_IMAGE, str(ROOT / "shop/db"))
    # Quotes and spaces prove that passwords are escaped.
    passwords = {u: f"it's {secrets.token_hex(8)}" for u in ("postgres", "shop_app", "shop_ops")}
    with container(
        "shop-db",
        *("--network", network, "--publish", "127.0.0.1::5432"),
        *(f"--cap-add={cap}" for cap in ("CHOWN", "DAC_OVERRIDE", "FOWNER", "SETGID", "SETUID")),
        *("--env", f"POSTGRES_PASSWORD={passwords['postgres']}"),
        *("--env", f"SHOP_APP_PASSWORD={passwords['shop_app']}"),
        *("--env", f"SHOP_OPS_PASSWORD={passwords['shop_ops']}"),
        SHOP_DB_IMAGE,
    ) as running:
        running.wait_healthy()
        yield ShopDb(running, passwords)
