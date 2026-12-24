"""Runs Docker for the command-line tools. Services on the server never use this."""

import os
import subprocess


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
