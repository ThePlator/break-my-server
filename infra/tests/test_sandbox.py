"""Starts real sandboxes from the template and checks what they can do and reach."""

import json
import os
import secrets
import socket
import subprocess
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from ipaddress import ip_network
from typing import Any

import httpx
import pytest

from bms_testing import ROOT, Container, docker

SERVICES = ("web", "api-v1", "api-v2", "db")
MB = 1024 * 1024
DB_CAPS = {"CHOWN", "DAC_OVERRIDE", "FOWNER", "SETGID", "SETUID"}

# Runs inside a sandbox. Prints "open" if it can connect, or the name of the error.
CONNECT = """
import socket, sys
try:
    socket.create_connection((sys.argv[1], int(sys.argv[2])), timeout=2).close()
    print("open")
except OSError as error:
    print(type(error).__name__)
"""


def script(*args: str) -> subprocess.CompletedProcess[str]:
    command = [str(ROOT / "infra/sandbox.sh"), *args]
    # A project name left in the shell must not move the sandbox to another project.
    env = {**os.environ, "COMPOSE_PROJECT_NAME": "bms-test-wrong-name"}
    return subprocess.run(
        command, capture_output=True, text=True, check=False, timeout=240, env=env
    )


def leftovers(sandbox_id: str) -> str:
    label = f"label=com.docker.compose.project=bms-sbx-{sandbox_id}"
    return (
        docker("ps", "--all", "--quiet", "--filter", label)
        + docker("network", "ls", "--quiet", "--filter", label)
        + docker("volume", "ls", "--quiet", "--filter", label)
    )


@dataclass(frozen=True)
class Sandbox:
    id: str

    def __getitem__(self, service: str) -> Container:
        return Container(f"bms-sbx-{self.id}-{service}")

    def inspect(self, service: str) -> dict[str, Any]:
        found: dict[str, Any] = json.loads(docker("inspect", self[service].name))[0]
        return found

    def address(self, service: str) -> str:
        networks = self.inspect(service)["NetworkSettings"]["Networks"]
        return str(networks[f"bms-sbx-{self.id}"]["IPAddress"])

    def connect(self, host: str, port: int) -> str:
        """Try a connection from inside the sandbox."""
        python = ("/app/.venv/bin/python", "-c", CONNECT)
        return docker("exec", self["api-v1"].name, *python, host, str(port))


@pytest.fixture(scope="module")
def sandboxes() -> Iterator[list[Sandbox]]:
    """Two sealed sandboxes, and a third one opened for a local browser."""
    letters = "abcdefghijklmnopqrstuvwxyz234567"
    made = [Sandbox("".join(secrets.choice(letters) for _ in range(6))) for _ in range(3)]
    try:
        built = script("build")
        assert built.returncode == 0, built.stderr
        commands = [("start", box.id) for box in made[:2]] + [("start", made[2].id, "0")]
        with ThreadPoolExecutor() as pool:
            for started in pool.map(lambda command: script(*command), commands):
                assert started.returncode == 0, started.stderr
        yield made
    finally:
        with ThreadPoolExecutor() as pool:
            list(pool.map(lambda box: script("wipe", box.id), made))


def test_the_good_release_runs_and_the_bad_one_waits(sandboxes: list[Sandbox]) -> None:
    for box in sandboxes:
        for service in ("web", "api-v1", "db"):
            assert box.inspect(service)["State"]["Health"]["Status"] == "healthy"
        assert box.inspect("api-v2")["State"]["Status"] == "created"


def test_sandboxes_do_not_share_orders(sandboxes: list[Sandbox]) -> None:
    order = """
import json, urllib.request as r
def post(path, body):
    headers = {"Content-Type": "application/json"}
    request = r.Request("http://web:8080/" + path, json.dumps(body).encode(), headers)
    return json.load(r.urlopen(request, timeout=5))
cart = post("carts", {"items": [{"product_id": 1, "qty": 2}]})
print(post("checkout", cart)["amount_paise"])
"""
    first, second = sandboxes[:2]
    assert docker("exec", first["api-v1"].name, "/app/.venv/bin/python", "-c", order) == "69800"
    count = ("psql", "-U", "postgres", "-d", "shop", "-Atc", "SELECT count(*) FROM orders")
    assert docker("exec", first["db"].name, *count) == "1"
    assert docker("exec", second["db"].name, *count) == "0"


def test_a_sandbox_reaches_only_itself(sandboxes: list[Sandbox]) -> None:
    first, second = sandboxes[:2]
    # The same check does connect where it should, so the failures below mean something.
    assert first.connect("web", 8080) == "open"
    assert first.connect(f"api-{first.id}", 8000) == "open"
    assert first.connect("db", 5432) == "open"

    assert first.connect("1.1.1.1", 443) != "open"
    assert first.connect("example.com", 443) == "gaierror"  # nor can it ask a DNS server
    assert first.connect(f"api-{second.id}", 8000) == "gaierror"
    for service, port in (("web", 8080), ("api-v1", 8000), ("db", 5432)):
        assert first.connect(second.address(service), port) != "open"

    network = json.loads(docker("network", "inspect", f"bms-sbx-{first.id}"))[0]
    # Checked as well as tried, because a firewall on the host could hide a missing setting.
    assert network["Internal"] is True
    assert network["Options"]["com.docker.network.bridge.gateway_mode_ipv4"] == "isolated"
    host = str(ip_network(network["IPAM"]["Config"][0]["Subnet"])[1])
    with socket.create_server(("0.0.0.0", 0)) as listening:  # noqa: S104
        assert first.connect(host, listening.getsockname()[1]) != "open"

    for service in SERVICES:
        settings = first.inspect(service)
        assert list(settings["NetworkSettings"]["Networks"]) == [f"bms-sbx-{first.id}"]
        assert not settings["HostConfig"]["PortBindings"]


def test_every_container_is_limited(sandboxes: list[Sandbox]) -> None:
    box = sandboxes[0]
    limits = {"web": (128, 0.25), "api-v1": (256, 0.5), "api-v2": (256, 0.5), "db": (256, 0.5)}
    for service, (memory, cpus) in limits.items():
        settings = box.inspect(service)["HostConfig"]
        assert settings["Memory"] == settings["MemorySwap"] == memory * MB
        assert settings["NanoCpus"] == cpus * 1e9
        assert settings["PidsLimit"] == 128
        assert settings["CapDrop"] == ["ALL"]
        added = {cap.removeprefix("CAP_") for cap in settings["CapAdd"] or []}
        assert added == (DB_CAPS if service == "db" else set())
        assert settings["SecurityOpt"] == ["no-new-privileges:true"]
        assert settings["ReadonlyRootfs"] is (service != "db")
        assert settings["RestartPolicy"]["Name"] == "unless-stopped"
        logs = {"max-size": "5m", "max-file": "2", "tag": "{{.Name}}"}
        assert settings["LogConfig"] == {"Type": "json-file", "Config": logs}
        assert not settings["Privileged"]
        assert not settings["Binds"]


def test_a_release_swaps_the_api_behind_the_same_page(sandboxes: list[Sandbox]) -> None:
    box = sandboxes[2]
    with httpx.Client(base_url=f"http://127.0.0.1:{box['web'].port(8080)}") as shop:

        def checkout() -> int:
            items = {"items": [{"product_id": 1, "qty": 1}]}
            return shop.post("/checkout", json=shop.post("/carts", json=items).json()).status_code

        assert checkout() == 200
        docker("stop", box["api-v1"].name)
        assert shop.get("/products").status_code == 503
        docker("start", box["api-v2"].name)
        box["api-v2"].wait_healthy(30)
        assert shop.get("/products").status_code == 200
        assert checkout() == 500
    # Opened for a browser, but still without internet.
    wget = ("wget", "-q", "-T", "2", "-O", "/dev/null", "http://1.1.1.1")
    assert "timed out" in docker("exec", box["web"].name, *wget, check=False)


def test_starting_an_existing_sandbox_is_refused(sandboxes: list[Sandbox]) -> None:
    again = script("start", sandboxes[0].id)
    assert again.returncode == 1
    assert "already exists" in again.stderr


@pytest.mark.usefixtures("sandboxes")  # only for the built images
def test_a_failed_start_leaves_nothing() -> None:
    with socket.create_server(("127.0.0.1", 0)) as taken:
        failed = script("start", "failed", str(taken.getsockname()[1]))
    assert failed.returncode == 1
    assert "did not start" in failed.stderr
    assert leftovers("failed") == ""


@pytest.mark.parametrize("bad", ["short", "UPPERS", "has018", "abcdef7", "../../"])
def test_bad_sandbox_ids_are_refused(bad: str) -> None:
    assert script("start", bad).returncode == 2


def test_wiping_leaves_nothing_and_can_be_repeated(sandboxes: list[Sandbox]) -> None:
    box = sandboxes[1]
    volumes = [mount["Name"] for mount in box.inspect("db")["Mounts"]]
    assert volumes
    assert leftovers(box.id)
    for _ in range(2):
        assert script("wipe", box.id).returncode == 0
        assert leftovers(box.id) == ""
    assert sandboxes[0].inspect("web")["State"]["Health"]["Status"] == "healthy"
    assert not set(volumes) & set(docker("volume", "ls", "--quiet").splitlines())
