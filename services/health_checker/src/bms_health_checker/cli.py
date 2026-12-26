"""Watch a sandbox on this machine, from the command line.

A sandbox is sealed, so the test orders come from a container on its network. This command
saves what that container prints, until the platform database exists.
"""

import argparse
import signal
import subprocess
import sys
from pathlib import Path

from bms_common.docker_cli import CommandError, docker
from bms_common.health import Check
from bms_common.ids import is_run_id, is_sandbox_id, new_run_id
from bms_common.limits import load_limits

ROOT = Path(__file__).parents[4]
IMAGE = "bms/health-checker:dev"
CHECKS = ROOT / "checks"


def read_checks(run_id: str) -> list[Check]:
    """Every saved test order of a run, oldest first."""
    try:
        saved = (CHECKS / f"{run_id}.jsonl").read_text()
    except FileNotFoundError:
        return []
    whole = saved[: saved.rfind("\n") + 1]  # the last line may be half written
    return [Check.model_validate_json(line) for line in whole.splitlines()]


def create(sandbox_id: str, label: str) -> str:
    """Create the container, but do not start it. Returns its ID."""
    if not docker("ps", "--all", "--quiet", "--filter", f"name=^bms-sbx-{sandbox_id}-db$"):
        start = f"infra/sandbox.sh start {sandbox_id}"
        raise CommandError(f"There is no sandbox {sandbox_id}. Start it first: {start}")
    name = f"bms-checker-{sandbox_id}"
    if docker("ps", "--all", "--quiet", "--filter", f"name=^{name}$"):
        raise CommandError(
            f"Sandbox {sandbox_id} is already being watched. "
            f"If that is not in another terminal, remove it: docker rm --force {name}"
        )
    limits = load_limits(ROOT / "config/limits.yaml")
    dockerfile = str(ROOT / "services/health_checker/Dockerfile")
    docker("build", "--quiet", "--tag", IMAGE, "--file", dockerfile, str(ROOT))
    return docker(
        "create",
        *("--name", name, "--label", label, "--network", f"bms-sbx-{sandbox_id}"),
        *("--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true"),
        *("--memory", "128m", "--pids-limit", "64"),
        *("--log-opt", "max-size=5m", "--log-opt", "max-file=2", "--log-opt", "tag={{.Name}}"),
        *(IMAGE, sandbox_id, limits.health.model_dump_json()),
    )


def follow(container: str, run_id: str) -> None:
    CHECKS.mkdir(exist_ok=True)
    command = ["docker", "start", "--attach", container]
    with (
        (CHECKS / f"{run_id}.jsonl").open("a", buffering=1) as file,
        subprocess.Popen(command, stdout=subprocess.PIPE, text=True) as running,  # noqa: S603
    ):
        for line in running.stdout or ():
            file.write(line)
            check = Check.model_validate_json(line)
            result = "passed" if check.passed else f"FAILED: {check.error}"
            print(f"{check.ts.astimezone():%H:%M:%S} {check.latency_ms:5} ms  {result}", flush=True)
    raise CommandError("The health checker stopped. Was the sandbox wiped?")


def stop(*_: object) -> None:
    raise KeyboardInterrupt


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="checker", description="Place test orders in a sandbox until you press Ctrl+C."
    )
    parser.add_argument("sandbox", nargs="?", default="devbox")
    parser.add_argument("--run", default=new_run_id(), help="run ID to save the results under")
    args = parser.parse_args()
    if not is_sandbox_id(args.sandbox):
        parser.error("a sandbox ID is six characters from a-z and 2-7")
    if not is_run_id(args.run):
        parser.error("a run ID is an r followed by ten characters from a-z and 2-7")

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGHUP, stop)  # the terminal was closed
    # Finds this container even if stopped while Docker is creating it, and never another one.
    label = f"checker={new_run_id()}"
    try:
        container = create(args.sandbox, label)
        print(f"Saving to checks/{args.run}.jsonl. Press Ctrl+C to stop.", flush=True)
        follow(container, args.run)
    except CommandError as error:
        sys.exit(str(error))
    except KeyboardInterrupt:
        pass
    finally:
        if left := docker("ps", "--all", "--quiet", "--filter", f"label={label}"):
            docker("rm", "--force", left)
