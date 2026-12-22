from collections.abc import Iterator

import pytest

from bms_testing import ShopDb, network, shop_api_image, shop_db


@pytest.fixture(scope="module")
def net() -> Iterator[str]:
    shop_api_image("v1")  # built here, so no test that measures time has to wait for it
    with network() as name:
        yield name


@pytest.fixture(scope="module")
def db(net: str) -> Iterator[ShopDb]:
    with shop_db(net) as running:
        yield running
