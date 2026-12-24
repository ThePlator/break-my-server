"""The health checker and its decisions on a real shop."""

import asyncio
import signal
import subprocess
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from itertools import pairwise

import pytest

from bms_common.health import Check, wait_alert, wait_ready, wait_recovery
from bms_common.ids import new_run_id
from bms_common.limits import load_limits
from bms_health_checker.cli import CHECKS, ROOT, read_checks
from bms_testing import Sandbox, checker, docker, sandbox, sandbox_script

LIMITS = load_limits(ROOT / "config/limits.yaml").health


@pytest.fixture(scope="module")
def box() -> Iterator[Sandbox]:
    with sandbox() as made:
        yield made


def command(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["checker", *args], capture_output=True, text=True, check=False)


def test_it_sees_the_shop_break_and_recover(box: Sandbox) -> None:
    with checker(box) as run:

        async def read() -> list[Check]:
            return read_checks(run)

        assert asyncio.run(asyncio.wait_for(wait_ready(read, LIMITS), 60)).passed

        carts, start = int(box.sql("SELECT count(*) FROM carts")), time.monotonic()
        time.sleep(4)
        added = int(box.sql("SELECT count(*) FROM carts")) - carts
        assert 7 < added / (time.monotonic() - start) < 12

        second = command(box.id)
        assert second.returncode == 1
        assert "already being watched" in second.stderr

        broken = datetime.now(UTC)
        docker("stop", "--time", "2", box["api-v1"].name)
        alert = asyncio.run(wait_alert(read, LIMITS, broken))
        assert alert.error in ("connection refused", "timeout")

        fixed = datetime.now(UTC)
        docker("start", box["api-v1"].name)
        assert asyncio.run(wait_recovery(read, LIMITS, fixed)).passed

        checks = read_checks(run)
        gaps = [(b.ts - a.ts).total_seconds() for a, b in pairwise(checks)]
        assert all(4.5 < gap < 5.5 for gap in gaps), gaps
        assert all(check.latency_ms < 3300 for check in checks)
        saved = int(box.sql("SELECT count(*) FROM orders"))
        assert saved >= sum(check.passed for check in checks)

    assert docker("ps", "-aq", "--filter", f"name=bms-checker-{box.id}") == ""


@pytest.fixture
def run() -> Iterator[str]:
    run_id = new_run_id()
    yield run_id
    (CHECKS / f"{run_id}.jsonl").unlink(missing_ok=True)


def start(box: Sandbox, run: str) -> subprocess.Popen[str]:
    """Run the command until its first order."""
    watching = subprocess.Popen(
        ["checker", box.id, "--run", run],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    assert watching.stdout
    first = [watching.stdout.readline() for _ in range(2)]
    assert "passed" in first[1], first
    return watching


@pytest.mark.parametrize("number", [signal.SIGINT, signal.SIGTERM, signal.SIGHUP])
def test_it_leaves_nothing_behind(box: Sandbox, run: str, number: signal.Signals) -> None:
    watching = start(box, run)
    watching.send_signal(number)
    output, _ = watching.communicate(timeout=15)
    assert "Traceback" not in output
    assert watching.returncode == 0
    assert docker("ps", "-aq", "--filter", f"name=bms-checker-{box.id}") == ""


def test_it_stops_when_the_sandbox_is_wiped(box: Sandbox, run: str) -> None:
    watching = start(box, run)
    assert sandbox_script("wipe", box.id).returncode == 0
    output, _ = watching.communicate(timeout=15)
    assert watching.returncode == 1
    assert "The health checker stopped" in output
    assert docker("network", "ls", "-q", "--filter", f"name={box.id}") == ""


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (("nobody",), "There is no sandbox nobody"),
        (("../../",), "a sandbox ID is"),
        (("nobody", "--run", "../x"), "a run ID is"),
    ],
)
def test_wrong_arguments_are_refused(arguments: list[str], message: str) -> None:
    done = command(*arguments)
    assert done.returncode != 0
    assert message in done.stderr
    assert "Traceback" not in done.stderr


def test_a_half_written_line_is_left_for_later(run: str) -> None:
    assert read_checks(run) == []
    CHECKS.mkdir(exist_ok=True)
    line = Check(ts=datetime.now(UTC), passed=True, latency_ms=9).model_dump_json()
    (CHECKS / f"{run}.jsonl").write_text(f"{line}\n{line[:20]}")
    assert len(read_checks(run)) == 1
