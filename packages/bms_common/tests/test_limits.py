from pathlib import Path

import pytest
from pydantic import ValidationError

from bms_common.limits import load_limits

FILE = Path(__file__).parents[3] / "config/limits.yaml"


def test_the_real_file_loads() -> None:
    assert load_limits(FILE).health.order_interval_s == 5


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("order_timeout_s: 3", "order_timeout_s: 5", "must be less than order_interval_s"),
        ("verify_orders: 24", "verify_orders: 24\n  typo: 1", "typo"),
        ("verify_orders: 24", "verify_orders: 0", "verify_orders"),
        ("verify_orders: 24", "", "verify_orders"),
    ],
)
def test_a_wrong_file_is_refused(tmp_path: Path, old: str, new: str, message: str) -> None:
    text = FILE.read_text()
    assert old in text
    wrong = tmp_path / "limits.yaml"
    wrong.write_text(text.replace(old, new))
    with pytest.raises(ValidationError, match=message):
        load_limits(wrong)
