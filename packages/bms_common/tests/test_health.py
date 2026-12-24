"""The decisions, on made-up results. Each letter is one order, 5 s apart: P passed, F failed."""

import asyncio
from collections.abc import Coroutine
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from bms_common.health import (
    Check,
    CheckerDownError,
    NoAlertError,
    Read,
    Verdict,
    wait_alert,
    wait_ready,
    wait_recovery,
    watch_window,
)
from bms_common.limits import load_limits

LIMITS = load_limits(Path(__file__).parents[3] / "config/limits.yaml").health
# Long ago, so a decision that is not made at once ends as silence instead of waiting.
START = datetime(2026, 1, 1, tzinfo=UTC)
IMPATIENT = LIMITS.model_copy(update={"silence_limit_s": 0.001})
PASSED = Verdict(passed=True)


def orders(results: str) -> Read:
    checks = [
        Check(
            ts=START + timedelta(seconds=5 * number),
            passed=result == "P",
            latency_ms=20,
            error=None if result == "P" else f"error {number}",
        )
        for number, result in enumerate(results)
    ]

    async def read() -> list[Check]:
        await asyncio.sleep(0.01)
        return checks

    return read


def failed(number: int) -> Verdict:
    return Verdict(passed=False, error=f"error {number}")


def after(number: int) -> datetime:
    """Just after this order started."""
    return START + timedelta(seconds=5 * number + 1)


def decide(waiting: Coroutine[None, None, Verdict]) -> Verdict | None:
    try:
        return asyncio.run(waiting)
    except CheckerDownError:
        return None  # not decided yet


@pytest.mark.parametrize(
    ("results", "verdict"),
    [("PPP", PASSED), ("FPPP", PASSED), ("", None), ("PP", None), ("PPPF", None), ("PPFPP", None)],
)
def test_ready(results: str, verdict: Verdict | None) -> None:
    assert decide(wait_ready(orders(results), IMPATIENT)) == verdict


@pytest.mark.parametrize(
    ("results", "verdict"),
    [
        ("PPFF", failed(3)),
        ("PPPFPFF", failed(6)),
        ("PPFFPPP", failed(3)),  # still an alert if it is read late
        ("PPF", None),
        ("PPFPFP", None),
        ("FFP", None),  # these started before the disaster
        ("FFF", None),
        ("PP" + "P" * 34 + "FF", failed(37)),
    ],
)
def test_alert(results: str, verdict: Verdict | None) -> None:
    assert decide(wait_alert(orders(results), IMPATIENT, after(1))) == verdict


def test_no_alert_in_time() -> None:
    with pytest.raises(NoAlertError) as caught:
        asyncio.run(wait_alert(orders("P" * 40), LIMITS, START))
    assert caught.value.reason == "no_alert"


def test_the_false_alarm_looks_like_a_real_one() -> None:
    alarm = asyncio.run(wait_alert(orders("PPP"), LIMITS, START, nothing_wrong=True))
    assert alarm == Verdict(passed=False, error="timeout")


@pytest.mark.parametrize(
    ("results", "verdict"),
    [
        ("FFPPP", PASSED),
        ("FFFFFPPP", PASSED),
        ("FFFPPFPPP", PASSED),
        ("PPPPP", PASSED),
        ("PPPP", None),  # only two of these started after the fix
        ("FFFFPP", None),
        ("FF" + "F" * 9, None),
        ("FF" + "F" * 6 + "PPP", PASSED),  # the third one started after 44 s
        ("FF" + "F" * 7 + "PPP", failed(8)),  # and here after 49 s
        ("FF" + "F" * 12, failed(10)),
    ],
)
def test_recovery(results: str, verdict: Verdict | None) -> None:
    assert decide(wait_recovery(orders(results), IMPATIENT, after(1))) == verdict


@pytest.mark.parametrize(
    ("results", "verdict"),
    [
        ("FF" + "P" * 24, PASSED),
        ("FF" + "P" * 24 + "F", PASSED),
        ("FF" + "P" * 23, None),
        ("FF" + "P" * 23 + "F", failed(25)),
        ("PPFP", failed(2)),
    ],
)
def test_window(results: str, verdict: Verdict | None) -> None:
    assert decide(watch_window(orders(results), IMPATIENT, after(1))) == verdict


@pytest.mark.parametrize("times", [(5, 60), (1, 6, 11, 50), (1, 50), (40, 45, 50)])
def test_missing_orders_are_not_a_failed_repair(times: tuple[int, ...]) -> None:
    checks = [
        Check(ts=START + timedelta(seconds=s), passed=s != 1, latency_ms=9, error="timeout")
        for s in times
    ]

    async def read() -> list[Check]:
        return checks

    with pytest.raises(CheckerDownError, match="too few"):
        asyncio.run(wait_recovery(read, LIMITS, START))


def test_silence_is_a_checker_failure() -> None:
    """It is reported once nothing new has come for the whole limit, and not before."""
    limits = LIMITS.model_copy(update={"silence_limit_s": 1.5})
    began = datetime.now(UTC)
    checks: list[Check] = []

    async def read() -> list[Check]:
        if len(checks) < 2:  # orders at 0 s and 1 s, then nothing
            checks.append(Check(ts=datetime.now(UTC), passed=True, latency_ms=9))
        return checks

    with pytest.raises(CheckerDownError) as caught:
        asyncio.run(wait_ready(read, limits))
    assert caught.value.reason == "checker_down"
    waited = datetime.now(UTC) - began
    assert timedelta(seconds=2.5) < waited < timedelta(seconds=4.5)
