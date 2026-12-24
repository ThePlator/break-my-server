"""Tries right and wrong fixes for every disaster on real sandboxes, and measures memory.

    uv run python disasters/prove.py

Takes about 10 minutes, so it is not part of the tests. Run it after changing the shop, a
disaster or a timing. The real health checker places the orders and gives the verdicts.
"""

import asyncio
import json
import re
import subprocess
import sys
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime

from bms_common.health import Check, wait_alert, wait_ready, wait_recovery, watch_window
from bms_common.limits import load_limits
from bms_health_checker.cli import read_checks
from bms_testing import ROOT, Sandbox, checker, docker, sandbox, sandbox_script

HEALTH = load_limits(ROOT / "config/limits.yaml").health
AT_ONCE = 4  # as many as the public site will run


def as_gateway(box: Sandbox, query: str) -> str:
    """Run a query with the gateway's own login, so its rights are tested too."""
    psql = ("psql", "-U", "shop_ops", "-d", "shop", "-v", "ON_ERROR_STOP=1", "-Atc", query)
    return docker("exec", box["db"].name, *psql)


# The gateway's four actions (LLD section 9).


def restart_api(box: Sandbox) -> None:
    running = next(v for v in ("api-v1", "api-v2") if box.inspect(v)["State"]["Running"])
    docker("restart", "--time", "2", box[running].name)


def restart_db(box: Sandbox) -> None:
    docker("restart", "--time", "2", box["db"].name)


def roll_back(box: Sandbox) -> None:
    docker("stop", "--time", "2", box["api-v2"].name)
    docker("start", box["api-v1"].name)
    as_gateway(box, "INSERT INTO releases (version) VALUES ('v1')")


def flag_off(box: Sandbox) -> None:
    as_gateway(
        box,
        """UPDATE feature_flags SET enabled = false, changed_at = now()
           WHERE name = 'cart_cache_v2'""",
    )


def flag_off_and_restart_api(box: Sandbox) -> None:
    flag_off(box)
    restart_api(box)


def end_idle_session(box: Sandbox) -> None:
    ended = as_gateway(
        box,
        """SELECT pg_terminate_backend(pid) FROM pg_stat_activity
           WHERE usename = 'shop_app' AND state = 'idle in transaction'
             AND state_change < now() - interval '5 seconds'""",
    )
    if ended != "t":
        raise RuntimeError(f"expected one stuck session, got {ended!r}")


def nothing(box: Sandbox) -> None:
    pass


@dataclass
class Case:
    disaster: str
    fix: Callable[[Sandbox], None]
    works: bool  # what the design says
    verdict: str = ""
    worked: bool | None = None
    alert_s: float | None = None
    peak: dict[str, float] = field(default_factory=dict)


CASES = [
    # The leak takes longest, so its cases start first.
    Case("memory_leak", restart_api, works=False),
    Case("memory_leak", flag_off_and_restart_api, works=True),
    Case("memory_leak", flag_off, works=True),
    Case("db_lock", end_idle_session, works=True),
    Case("db_lock", restart_db, works=True),
    Case("bad_release", roll_back, works=True),
    Case("nothing_wrong", nothing, works=True),
    Case("db_lock", restart_api, works=False),
    Case("bad_release", restart_api, works=False),
    Case("bad_release", restart_db, works=False),
]


def watch_memory(peaks: dict[str, dict[str, float]], done: threading.Event) -> None:
    """Keep the highest memory of every container, by sandbox. Reads from outside them."""
    units = {"B": 0, "KiB": 1 / 1024, "MiB": 1, "GiB": 1024}
    while not done.wait(0.5):
        stats = docker("stats", "--no-stream", "--format", "{{.Name}} {{.MemUsage}}", check=False)
        for name, amount, unit in re.findall(r"^bms-sbx-(\S+) ([\d.]+)(\w+) /", stats, re.M):
            sandbox_id, service = name.split("-")[:2]
            if sandbox_id in peaks:
                peak = peaks[sandbox_id]
                peak[service] = max(peak.get(service, 0), float(amount) * units[unit])


async def judge(case: Case, box: Sandbox, run_id: str) -> str:
    async def read() -> list[Check]:
        return read_checks(run_id)

    await asyncio.wait_for(wait_ready(read, HEALTH), 60)
    injected = datetime.now(UTC)
    command = ["disaster", "inject", case.disaster, box.id]
    await asyncio.to_thread(subprocess.run, command, check=True, capture_output=True)
    if case.disaster != "nothing_wrong":
        await wait_alert(read, HEALTH, injected)
        case.alert_s = (datetime.now(UTC) - injected).total_seconds()

    await asyncio.to_thread(case.fix, box)
    fixed = datetime.now(UTC)
    if not (await wait_recovery(read, HEALTH, fixed)).passed:
        case.worked = False
        return "orders kept failing"
    recovered = datetime.now(UTC)
    if not (await watch_window(read, HEALTH, recovered)).passed:
        case.worked = False
        number = sum(check.passed for check in await read() if check.ts > recovered) + 1
        return f"worked for a while, then order {number} of the check failed"
    case.worked = True
    return f"works, recovered in {(recovered - fixed).total_seconds():.0f} s"


def run(case: Case, peaks: dict[str, dict[str, float]]) -> None:
    try:
        with sandbox() as box, checker(box) as run_id:
            peaks[box.id] = case.peak
            case.verdict = asyncio.run(judge(case, box, run_id))
    except Exception as error:  # one broken case must not hide the others
        case.verdict = f"ERROR: {error}"
    print(json.dumps([case.disaster, case.fix.__name__, case.verdict]), file=sys.stderr, flush=True)


def main() -> None:
    sandbox_script("build")
    peaks: dict[str, dict[str, float]] = {}
    done = threading.Event()
    with ThreadPoolExecutor(1) as watcher, ThreadPoolExecutor(AT_ONCE) as pool:
        watching = watcher.submit(watch_memory, peaks, done)
        list(pool.map(lambda case: run(case, peaks), CASES))
        done.set()
        watching.result()
    print("| Disaster | Fix | Result | As designed | Alert after | Peak MB: web, API, db, total |")
    print("| --- | --- | --- | --- | --- | --- |")
    for case in CASES:
        right = "yes" if case.worked is case.works else "NO"
        alert = f"{case.alert_s:.0f} s" if case.alert_s else "none"
        parts = [case.peak.get(name, 0) for name in ("web", "api", "db")]
        memory = ", ".join(f"{mb:.0f}" for mb in [*parts, sum(parts)])
        fix = case.fix.__name__.replace("_", " ")
        print(f"| {case.disaster} | {fix} | {case.verdict} | {right} | {alert} | {memory} |")
    sys.exit(any(case.worked is not case.works for case in CASES))


if __name__ == "__main__":
    main()
