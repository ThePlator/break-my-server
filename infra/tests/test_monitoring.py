"""Starts the real metrics and logs next to two real shops, one of them broken."""

import json
import secrets
import subprocess
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import pytest

from bms_common.shop_metrics import SHOP_METRICS, shop_metric_query
from bms_testing import Container, Sandbox, checker, docker, monitoring_script, sandbox

CONNECT = """
import socket, sys
try:
    socket.create_connection((sys.argv[1], int(sys.argv[2])), timeout=2).close()
    print("open")
except OSError as error:
    print(type(error).__name__)
"""


@dataclass(frozen=True)
class Monitoring:
    name: str
    targets: Path
    broken: Sandbox
    healthy: Sandbox

    def __getitem__(self, tool: str) -> Container:
        return Container(f"{self.name}-{tool}")

    def metric(self, name: str, box: Sandbox) -> dict[str, float]:
        """The newest value of each series, by its own label."""
        url = f"http://127.0.0.1:{self['prometheus'].port(9090)}/api/v1/query"
        reply = httpx.get(url, params={"query": shop_metric_query(name, box.id)}).json()
        return {
            series["metric"].get("route", series["metric"].get("pool", "")): float(
                series["value"][1]
            )
            for series in reply["data"]["result"]
        }

    def loki(self, path: str, **params: str) -> Any:
        url = f"http://127.0.0.1:{self['loki'].port(3100)}/loki/api/v1/{path}"
        return httpx.get(url, params=params).raise_for_status().json()["data"]

    def lines(self, query: str) -> list[str]:
        found = self.loki("query_range", query=query, since="1h", limit="5000")["result"]
        return [line for stream in found for _, line in stream["values"]]


def wait_until(ready: Callable[[], object], seconds: float = 90) -> None:
    deadline = time.monotonic() + seconds
    while not ready():
        assert time.monotonic() < deadline, "gave up waiting"
        time.sleep(1)


def networks(container: Container) -> set[str]:
    return set(json.loads(docker("inspect", container.name))[0]["NetworkSettings"]["Networks"])


@pytest.fixture(scope="module")
def monitoring(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Monitoring]:
    name = f"bms-test-{secrets.token_hex(4)}"
    targets = tmp_path_factory.mktemp("monitoring") / "targets"
    with pytest.MonkeyPatch.context() as env:
        # Not the names and ports of the stack a developer may have running.
        env.setenv("MONITORING", name)
        env.setenv("TARGETS", str(targets))
        env.setenv("PROMETHEUS_PORT", "0")
        env.setenv("LOKI_PORT", "0")
        try:
            # One shop is older than the monitoring and one is newer. Both must be found.
            with sandbox() as broken:
                started = monitoring_script("start")
                assert started.returncode == 0, started.stderr
                with sandbox() as healthy, checker(broken), checker(healthy):
                    subprocess.run(["disaster", "inject", "bad_release", broken.id], check=True)
                    for box in (broken, healthy):
                        port = box["web"].port(8080)
                        httpx.get(f"http://127.0.0.1:{port}/products")
                    yield Monitoring(name, targets, broken, healthy)
        finally:
            monitoring_script("stop")


def test_all_five_metrics_have_data(monitoring: Monitoring) -> None:
    broken, healthy = monitoring.broken, monitoring.healthy
    for box in (broken, healthy):
        for name in SHOP_METRICS:
            wait_until(lambda name=name, box=box: monitoring.metric(name, box))  # type: ignore[misc]
    wait_until(lambda: monitoring.metric("api_error_rate", broken).get("/checkout", 0) > 0.5)
    wait_until(lambda: monitoring.metric("orders_per_min", healthy)[""] > 5)

    assert monitoring.metric("api_error_rate", broken)["/carts"] == 0
    assert monitoring.metric("api_error_rate", healthy)["/checkout"] == 0
    assert 0 < monitoring.metric("api_p95_ms", healthy)["/checkout"] < 2500
    assert monitoring.metric("db_connections", healthy).keys() == {"browse", "checkout"}
    shown = monitoring.metric("api_memory_mb", healthy)[""]
    assert 40 < shown < 130  # the API starts at about 55 MB


def test_logs_can_be_searched_by_sandbox_and_service(monitoring: Monitoring) -> None:
    for box in (monitoring.broken, monitoring.healthy):
        for service in ("web", "api", "db"):
            wait_until(
                lambda box=box, service=service: monitoring.lines(  # type: ignore[misc]
                    f'{{sandbox="{box.id}", service="{service}"}}'
                )
            )

    def search(box: Sandbox, text: str) -> str:
        found = monitoring_script("logs", box.id, "api", text)
        assert found.returncode == 0, found.stderr
        return found.stdout

    wait_until(lambda: search(monitoring.broken, "total_paise"))
    # The error comes from `v2`, and the search calls it `api` like any other version.
    assert 'column \\"total_paise\\"' in search(monitoring.broken, 'column \\"total_paise')
    assert search(monitoring.healthy, "total_paise") == ""


def test_platform_logs_stay_separate(monitoring: Monitoring) -> None:
    wait_until(lambda: "injected\n" in monitoring.lines('{platform="injector"}'))
    wait_until(lambda: monitoring.lines('{platform="checker"}'))

    # Every line has one set of labels or the other, never both and never anything more.
    labels = {frozenset(stream) for stream in monitoring.loki("series", since="1h")}
    assert labels == {frozenset({"sandbox", "service"}), frozenset({"platform"})}

    ours = f'{{sandbox=~"{monitoring.broken.id}|{monitoring.healthy.id}"}}'
    assert monitoring.lines(ours)
    assert monitoring.lines(f'{ours} |~ "(?i)inject|disaster|bad_release"') == []


def test_a_sandbox_cannot_reach_the_monitoring(monitoring: Monitoring) -> None:
    network = f"bms-sbx-{monitoring.healthy.id}"
    inspected = json.loads(docker("inspect", monitoring["prometheus"].name))[0]
    address = inspected["NetworkSettings"]["Networks"][network]["IPAddress"]
    python = ("exec", monitoring.healthy["api-v1"].name, "/app/.venv/bin/python", "-c", CONNECT)
    assert docker(*python, "db", "5432") == "open"
    assert docker(*python, address, "9090") == "ConnectionRefusedError"

    assert networks(monitoring["loki"]) == {monitoring.name}
    assert networks(monitoring["alloy"]) == {monitoring.name}


def test_no_tool_has_access_to_docker(monitoring: Monitoring) -> None:
    for tool in ("prometheus", "loki", "alloy"):
        found = json.loads(docker("inspect", monitoring[tool].name))[0]
        mounts = {mount["Destination"]: mount for mount in found["Mounts"]}
        assert not any("docker.sock" in mount["Source"] for mount in mounts.values())
        assert found["HostConfig"]["CapDrop"] == ["ALL"]
        logs = "/var/lib/docker/containers"
        assert (logs in mounts) is (tool == "alloy")
        assert not mounts.get(logs, {"RW": False})["RW"]


def test_a_wiped_sandbox_is_forgotten(monitoring: Monitoring) -> None:
    with sandbox() as box:
        assert (monitoring.targets / f"{box.id}.json").exists()
        assert f"bms-sbx-{box.id}" in networks(monitoring["prometheus"])
    assert not (monitoring.targets / f"{box.id}.json").exists()
    assert f"bms-sbx-{box.id}" not in networks(monitoring["prometheus"])
    assert docker("network", "ls", "--quiet", "--filter", f"name={box.id}") == ""


@pytest.mark.parametrize("bad", [("devbox",), ("UPPERS", "api"), ("devbox", 'api"} or {a="')])
def test_a_search_with_bad_words_is_refused(bad: tuple[str, ...]) -> None:
    assert monitoring_script("logs", *bad).returncode == 2
