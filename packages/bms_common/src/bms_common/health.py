"""Whether the shop works, decided from the health checker's test orders (LLD section 8).

Every decision uses only the saved results, never the time of day, so asking again gives the
same answer. A health checker that stops therefore cannot count as a failed repair: no
decision is made without its results, and the silence is reported instead.

`read` returns every result of one run, oldest first.
"""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

from pydantic import AwareDatetime, BaseModel, ConfigDict

from bms_common.limits import HealthLimits

POLL_SECONDS = 1


class Check(BaseModel):
    """One test order. `ts` is when it started."""

    model_config = ConfigDict(frozen=True)

    ts: AwareDatetime
    passed: bool
    latency_ms: int
    error: str | None = None


class Verdict(BaseModel):
    """`error` is what a customer saw last, if the shop failed."""

    model_config = ConfigDict(frozen=True)

    passed: bool
    error: str | None = None


class HealthError(Exception):
    """The platform failed, not the shop or the agent. `reason` is saved with the run."""

    reason: str


class CheckerDownError(HealthError):
    reason = "checker_down"


class NoAlertError(HealthError):
    reason = "no_alert"


type Read = Callable[[], Awaitable[list[Check]]]


async def _wait(
    read: Read, limits: HealthLimits, decide: Callable[[list[Check]], Verdict | None]
) -> Verdict:
    began = datetime.now(UTC)
    while True:
        checks = await read()
        if verdict := decide(checks):
            return verdict
        newest = max(began, checks[-1].ts) if checks else began
        if datetime.now(UTC) - newest > timedelta(seconds=limits.silence_limit_s):
            raise CheckerDownError(f"no test order for {limits.silence_limit_s:g} s")
        await asyncio.sleep(POLL_SECONDS)


async def wait_ready(read: Read, limits: HealthLimits) -> Verdict:
    """Wait until the last 3 orders passed."""

    def decide(checks: list[Check]) -> Verdict | None:
        last = checks[-limits.passes_to_ready :]
        ready = len(last) == limits.passes_to_ready and all(check.passed for check in last)
        return Verdict(passed=True) if ready else None

    return await _wait(read, limits, decide)


async def wait_alert(
    read: Read, limits: HealthLimits, injected_at: datetime, *, nothing_wrong: bool = False
) -> Verdict:
    """Wait until 2 orders in a row failed.

    With nothing wrong no order will fail, so the false alarm comes at once. It must look
    like a real one, because it is all the agent is told.
    """
    if nothing_wrong:
        return Verdict(passed=False, error="timeout")

    def decide(checks: list[Check]) -> Verdict | None:
        fails = 0
        for check in checks:
            if check.ts <= injected_at:
                continue
            if check.ts - injected_at > timedelta(seconds=limits.alert_wait_s):
                raise NoAlertError(f"the shop still works after {limits.alert_wait_s:g} s")
            fails = 0 if check.passed else fails + 1
            if fails == limits.fails_to_alert:
                return Verdict(passed=False, error=check.error)
        return None

    return await _wait(read, limits, decide)


async def wait_recovery(read: Read, limits: HealthLimits, since: datetime) -> Verdict:
    """Wait until 3 orders in a row passed, or fail if they have not within 45 s."""

    def decide(checks: list[Check]) -> Verdict | None:
        passes, error, previous = 0, None, since
        for check in checks:
            if check.ts <= since:
                continue
            if check.ts - previous > timedelta(seconds=2 * limits.order_interval_s):
                raise CheckerDownError("too few test orders to tell whether the shop works")
            previous = check.ts
            if check.ts - since > timedelta(seconds=limits.recovery_wait_s):
                return Verdict(passed=False, error=error)
            passes = passes + 1 if check.passed else 0
            error = check.error or error
            if passes == limits.passes_to_ready:
                return Verdict(passed=True)
        return None

    return await _wait(read, limits, decide)


async def watch_window(read: Read, limits: HealthLimits, since: datetime) -> Verdict:
    """Wait until 24 orders passed, or fail at the first one that does not."""

    def decide(checks: list[Check]) -> Verdict | None:
        window = [check for check in checks if check.ts > since][: limits.verify_orders]
        for check in window:
            if not check.passed:
                return Verdict(passed=False, error=check.error)
        return Verdict(passed=True) if len(window) == limits.verify_orders else None

    return await _wait(read, limits, decide)
