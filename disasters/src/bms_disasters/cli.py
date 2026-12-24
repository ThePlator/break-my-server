"""Break and restore a sandbox on this machine, from the command line.

A sandbox is sealed, so the work happens in an injector container on its network. That
container is also the memory of what was done: while it exists, its run is not injected again.
"""

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import yaml

from bms_common.ids import is_run_id, is_sandbox_id, new_run_id
from bms_disasters.__main__ import INJECTED
from bms_disasters.faults import DISASTERS

ROOT = Path(__file__).parents[3]
IMAGE = "bms/injector:dev"
WAIT_SECONDS = 45
RESETTING = "reset"  # stands where the disaster's name would be


class CommandError(Exception):
    """A problem with a message that is ready to show."""


def docker(*args: str, env: dict[str, str] | None = None) -> str:
    done = subprocess.run(  # noqa: S603 - the arguments are checked IDs and fixed words
        ["docker", *args],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, **(env or {})},
    )
    if done.returncode:
        raise CommandError(f"docker {args[0]} failed: {done.stderr.strip()}")
    return done.stdout.strip()


def inspect(container: str) -> dict[str, Any] | None:
    found = docker("ps", "--all", "--quiet", "--filter", f"name=^{container}$")
    return json.loads(docker("inspect", found))[0] if found else None


def wait_for(container: str) -> dict[str, Any] | None:
    """Docker reserves the name of a new container a moment before it lists the container."""
    deadline = time.monotonic() + 10
    while (found := inspect(container)) is None and time.monotonic() < deadline:
        time.sleep(0.1)
    return found


def run_injector(sandbox_id: str, *options: str, command: tuple[str, ...]) -> str:
    database = inspect(f"bms-sbx-{sandbox_id}-db")
    if database is None:
        start = f"infra/sandbox.sh start {sandbox_id}"
        raise CommandError(f"There is no sandbox {sandbox_id}. Start it first: {start}")
    env = dict(line.split("=", 1) for line in database["Config"]["Env"])
    docker("build", "--quiet", "--tag", IMAGE, "--file", f"{ROOT}/disasters/Dockerfile", str(ROOT))
    return docker(
        "run",
        *options,
        *("--network", f"bms-sbx-{sandbox_id}"),
        *("--volume", "/var/run/docker.sock:/var/run/docker.sock"),
        *("--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true"),
        *("--memory", "128m", "--pids-limit", "64"),
        *("--env", "SHOP_APP_PASSWORD", IMAGE, *command),
        env={"SHOP_APP_PASSWORD": env["SHOP_APP_PASSWORD"]},
    )


def inject(disaster: str, sandbox_id: str, run_id: str | None) -> str:
    """Break the sandbox and return the run ID. Repeating it for the same run changes nothing."""
    injector = f"bms-injector-{sandbox_id}"
    run_id = run_id or new_run_id()  # a new ID never matches the run that is already there
    before = inspect(injector)
    if before is None:
        limits = yaml.safe_load((ROOT / "config/limits.yaml").read_text())
        try:
            run_injector(
                sandbox_id,
                *("--detach", "--name", injector),
                *("--label", f"run={run_id}", "--label", f"disaster={disaster}"),
                command=("inject", disaster, sandbox_id, str(limits["health"]["leak_carts_per_s"])),
            )
        except CommandError as error:
            if "is already in use" not in str(error):
                raise
            before = wait_for(injector)  # another call was faster
            if before is None:
                raise
    if before:
        labels = before["Config"]["Labels"]
        if labels["disaster"] == RESETTING:
            raise CommandError(
                f"Sandbox {sandbox_id} is being reset, or its last reset failed. "
                f"Try again, or reset it again: uv run disaster reset {sandbox_id}"
            )
        if (labels["run"], labels["disaster"]) != (run_id, disaster):
            raise CommandError(
                f"Sandbox {sandbox_id} is already broken: {labels['disaster']} in run "
                f"{labels['run']}. Reset it first: uv run disaster reset {sandbox_id}"
            )

    deadline = time.monotonic() + WAIT_SECONDS
    while INJECTED not in docker("logs", injector).splitlines():
        state = inspect(injector)
        if state is None or not state["State"]["Running"] or time.monotonic() > deadline:
            raise CommandError(
                f"The disaster did not start. See: docker logs {injector}\n"
                f"Then reset it: uv run disaster reset {sandbox_id}"
            )
        time.sleep(0.2)
    return run_id


def reset(sandbox_id: str) -> None:
    injector = f"bms-injector-{sandbox_id}"
    if inspect(injector):
        docker("stop", "--time", "3", injector)  # closes the session that holds the lock
        docker("rm", "--force", injector)
    # Under the same name, so no disaster can start before this is done. It is removed only
    # after it worked, so a sandbox that is half reset cannot be used either.
    labels = ("--label", "run=", "--label", f"disaster={RESETTING}")
    run_injector(sandbox_id, "--name", injector, *labels, command=("reset", sandbox_id))
    docker("rm", injector)


def main() -> None:
    parser = argparse.ArgumentParser(prog="disaster", description="Break or restore a sandbox.")
    commands = parser.add_subparsers(dest="command", required=True)
    breaking = commands.add_parser("inject", help="cause a disaster")
    breaking.add_argument("disaster", choices=DISASTERS)
    breaking.add_argument("sandbox", nargs="?", default="devbox")
    breaking.add_argument("--run", help="run ID; repeating the same one changes nothing")
    restoring = commands.add_parser("reset", help="undo whatever was done")
    restoring.add_argument("sandbox", nargs="?", default="devbox")
    args = parser.parse_args()

    if not is_sandbox_id(args.sandbox):
        parser.error("a sandbox ID is six characters from a-z and 2-7")
    try:
        if args.command == "reset":
            reset(args.sandbox)
            print(f"Sandbox {args.sandbox} works again.")
        elif args.run and not is_run_id(args.run):
            parser.error("a run ID is an r followed by ten characters from a-z and 2-7")
        else:
            run_id = inject(args.disaster, args.sandbox, args.run)
            print(f"Sandbox {args.sandbox} now has {args.disaster}, in run {run_id}.")
    except CommandError as error:
        sys.exit(str(error))
