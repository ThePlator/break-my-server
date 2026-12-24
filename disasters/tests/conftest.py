import subprocess
import time
from collections.abc import Iterator
from dataclasses import dataclass

import httpx
import pytest

from bms_testing import Sandbox, docker, sandbox


@dataclass(frozen=True)
class Broken:
    """A sandbox with its website, and the `disaster` command that breaks it."""

    box: Sandbox
    web: httpx.Client

    def command(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["disaster", *args], capture_output=True, text=True, check=False)

    def inject(self, disaster: str, run_id: str) -> None:
        done = self.command("inject", disaster, self.box.id, "--run", run_id)
        assert done.returncode == 0, done.stderr

    def reset(self) -> None:
        done = self.command("reset", self.box.id)
        assert done.returncode == 0, done.stderr

    def order(self) -> int:
        cart = self.web.post("/carts", json={"items": [{"product_id": 1, "qty": 1}]})
        assert cart.status_code == 201, "carts keep working in every disaster"
        return self.web.post("/checkout", json=cart.json()).status_code

    def locks(self) -> str:
        """Sessions that hold the whole `orders` table."""
        return self.box.sql(
            """SELECT pid FROM pg_locks
               WHERE relation = 'orders'::regclass AND mode = 'AccessExclusiveLock'"""
        )

    def carts_per_second(self) -> float:
        """Only the health checker sends traffic. If the injector did, it could give itself away."""
        count = "SELECT count(*) FROM carts"
        before, start = int(self.box.sql(count)), time.monotonic()
        time.sleep(4)
        return (int(self.box.sql(count)) - before) / (time.monotonic() - start)

    def state(self) -> dict[str, object]:
        """Everything a disaster may change, apart from orders and logs."""
        services = ("api-v1", "api-v2", "db", "web")
        flags = "SELECT name, enabled, changed_at::date FROM feature_flags ORDER BY name"
        return {
            "running": {s: self.box.inspect(s)["State"]["Running"] for s in services},
            "flags": self.box.sql(flags),
            "releases": self.box.sql("SELECT id, version, deployed_at FROM releases ORDER BY id"),
            "locks": self.locks(),
            "injector": docker("ps", "-aq", "--filter", f"name=bms-injector-{self.box.id}"),
        }


@pytest.fixture(scope="module")
def shop() -> Iterator[Broken]:
    with sandbox() as box:
        address = f"http://127.0.0.1:{box['web'].port(8080)}"
        with httpx.Client(base_url=address, timeout=8) as web:
            yield Broken(box, web)
