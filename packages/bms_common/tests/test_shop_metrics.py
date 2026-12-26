import pytest

from bms_common.shop_metrics import SHOP_METRICS, shop_metric_query


@pytest.mark.parametrize("name", SHOP_METRICS)
def test_every_part_of_a_query_is_limited_to_one_sandbox(name: str) -> None:
    query = shop_metric_query(name, "h4t2ma")
    assert query.count("{") == query.count('{sandbox="h4t2ma"') > 0


def test_nothing_else_can_be_asked() -> None:
    with pytest.raises(ValueError, match="unknown metric"):
        shop_metric_query("bms_runs_total", "h4t2ma")
    with pytest.raises(ValueError, match="invalid sandbox ID"):
        shop_metric_query("api_memory_mb", 'x"} or {a="')
