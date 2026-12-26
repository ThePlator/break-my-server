"""Helpers that run the real containers in tests."""

import fcntl
import json
import os
import secrets
import subprocess
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import psycopg

from bms_common.ids import new_run_id, new_sandbox_id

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


def build(tag: str, *args: str) -> None:
    """Build an image. Test files run in parallel, so one builds and the rest use its cache."""
    with (Path(tempfile.gettempdir()) / "bms-test-build.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        docker("build", "--quiet", "--tag", tag, *args)


@dataclass(frozen=True)
class Container:
    name: str

    def port(self, inside: int) -> int:
        """The local port, which changes when a container restarts."""
        return int(docker("port", self.name, f"{inside}/tcp").splitlines()[0].rsplit(":", 1)[1])

    def logs(self, since: str = "0") -> str:
        return docker("logs", "--since", since, self.name)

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
    build(SHOP_DB_IMAGE, str(ROOT / "shop/db"))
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


@contextmanager
def shop_web(network: str, *args: str) -> Iterator[Container]:
    """Build and start the shop website. It finds the API under the name `api`."""
    build("bms-shop-web:test", str(ROOT / "shop/web"))
    with container(
        "shop-web",
        *("--read-only", "--tmpfs", "/tmp", "--network", network),  # noqa: S108
        *("--publish", "127.0.0.1::8080", *args),
        "bms-shop-web:test",
    ) as running:
        running.wait_healthy()
        yield running


def shop_api_image(version: str) -> str:
    """Build one version of the shop API, and return its tag."""
    tag = f"bms-shop-api:test-{version}"
    dockerfile = str(ROOT / "shop/api/Dockerfile")
    build(tag, "--file", dockerfile, "--build-arg", f"SHOP_VERSION={version}", str(ROOT))
    return tag


@contextmanager
def shop_api(network: str, db: ShopDb, *args: str, version: str = "v1") -> Iterator[Container]:
    with container(
        "shop-api",
        *("--read-only", "--cpus", "0.5", "--network", network, "--publish", "127.0.0.1::8000"),
        *("--env", f"PGHOST={db.container.name}", "--env", "PGDATABASE=shop"),
        *("--env", "PGUSER=shop_app", "--env", f"PGPASSWORD={db.passwords['shop_app']}"),
        *args,
        shop_api_image(version),
    ) as running:
        yield running


def sandbox_script(*args: str) -> subprocess.CompletedProcess[str]:
    return _script("sandbox.sh", *args)


def monitoring_script(*args: str) -> subprocess.CompletedProcess[str]:
    return _script("monitoring.sh", *args)


def _script(name: str, *args: str) -> subprocess.CompletedProcess[str]:
    command = [str(ROOT / "infra" / name), *args]
    # A project name left in the shell must not move the sandbox to another project.
    env = {**os.environ, "COMPOSE_PROJECT_NAME": "bms-test-wrong-name"}
    return subprocess.run(
        command, capture_output=True, text=True, check=False, timeout=240, env=env
    )


@dataclass(frozen=True)
class Sandbox:
    id: str

    def __getitem__(self, service: str) -> Container:
        return Container(f"bms-sbx-{self.id}-{service}")

    def inspect(self, service: str) -> dict[str, Any]:
        found: dict[str, Any] = json.loads(docker("inspect", self[service].name))[0]
        return found

    def sql(self, query: str) -> str:
        psql = ("psql", "-U", "postgres", "-d", "shop", "-Atc", query)
        return docker("exec", self["db"].name, *psql)


@contextmanager
def sandbox() -> Iterator[Sandbox]:
    """One complete sandbox, with its website open on a local port."""
    made = Sandbox(new_sandbox_id())
    try:
        started = sandbox_script("start", made.id, "0")
        if started.returncode:
            raise RuntimeError(started.stderr)
        yield made
    finally:
        sandbox_script("wipe", made.id)


@contextmanager
def checker(box: Sandbox) -> Iterator[str]:
    """Watch a sandbox with the real health checker. Yields the run ID of its results."""
    run_id = new_run_id()
    watching = subprocess.Popen(
        ["checker", box.id, "--run", run_id], stdout=subprocess.PIPE, stderr=subprocess.STDOUT
    )
    try:
        first = watching.stdout.readline().decode() if watching.stdout else ""
        if run_id not in first:
            raise RuntimeError(f"the health checker did not start: {first}")
        yield run_id
    finally:
        watching.terminate()
        watching.communicate(timeout=30)
        (ROOT / f"checks/{run_id}.jsonl").unlink(missing_ok=True)
