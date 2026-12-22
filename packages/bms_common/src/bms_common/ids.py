"""Run, sandbox and action identifiers (LLD section 2)."""

import re
import secrets

_ALPHABET = "abcdefghijklmnopqrstuvwxyz234567"
_RUN_ID = re.compile(r"r[a-z2-7]{10}")
_SANDBOX_ID = re.compile(r"[a-z2-7]{6}")


def _random(length: int) -> str:
    return "".join(secrets.choice(_ALPHABET) for _ in range(length))


def new_run_id() -> str:
    return "r" + _random(10)


def new_sandbox_id() -> str:
    return _random(6)


def is_run_id(value: str) -> bool:
    return _RUN_ID.fullmatch(value) is not None


def is_sandbox_id(value: str) -> bool:
    return _SANDBOX_ID.fullmatch(value) is not None


def action_id(run_id: str, step: int) -> str:
    """Return the same ID for the same step, so a repeated step is recognised."""
    if not is_run_id(run_id):
        raise ValueError(f"invalid run ID: {run_id!r}")
    if step < 1:
        raise ValueError(f"step must be 1 or more, got {step}")
    return f"{run_id}-{step}"
