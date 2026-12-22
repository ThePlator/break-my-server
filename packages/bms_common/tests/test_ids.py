import pytest

from bms_common.ids import action_id, is_run_id, is_sandbox_id, new_run_id, new_sandbox_id


def test_new_ids_are_valid_and_unique() -> None:
    runs = {new_run_id() for _ in range(1000)}
    assert len(runs) == 1000
    assert all(is_run_id(run) for run in runs)
    assert all(is_sandbox_id(new_sandbox_id()) for _ in range(1000))


@pytest.mark.parametrize(
    "value",
    ["", "h4t2m", "h4t2maa", "H4T2MA", "h4t2m1", "h4t2ma\n", "../etc", "h4;rm "],
)
def test_bad_sandbox_ids_are_refused(value: str) -> None:
    assert not is_sandbox_id(value)


@pytest.mark.parametrize(
    "value", ["", "rk3v7m2q7x", "xk3v7m2q7xa", "rk3v7m2q7xa\n", "rk3v7m2q7xa-7"]
)
def test_bad_run_ids_are_refused(value: str) -> None:
    assert not is_run_id(value)


def test_action_id_is_the_same_for_a_repeated_step() -> None:
    assert action_id("rk3v7m2q7xa", 7) == "rk3v7m2q7xa-7"
    assert action_id("rk3v7m2q7xa", 7) == action_id("rk3v7m2q7xa", 7)


def test_action_id_refuses_bad_input() -> None:
    with pytest.raises(ValueError, match="invalid run ID"):
        action_id("not-a-run", 1)
    with pytest.raises(ValueError, match="1 or more"):
        action_id("rk3v7m2q7xa", 0)
