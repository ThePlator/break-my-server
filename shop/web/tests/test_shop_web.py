"""Uses the shop website like a visitor: in Chrome, under a path prefix, with the real API."""

import json
import re
import time
from collections.abc import Iterator

import httpx
import pytest
from playwright.sync_api import Browser, Page, Route, expect, sync_playwright

from bms_testing import ROOT, Container, ShopDb, container, docker, shop_api, shop_web

API = ("--network-alias", "api", "--env", "SHOP_STARTUP_SECONDS=0")
PAID = re.compile(r"Paid")
FAILED = re.compile(r"Checkout failed")


@pytest.fixture(scope="module")
def api(net: str, db: ShopDb) -> Iterator[Container]:
    with shop_api(net, db, *API) as running:
        running.wait_healthy(20)
        yield running


@pytest.fixture(scope="module")
def web(net: str) -> Iterator[Container]:
    with shop_web(net, "--network-alias", "web") as running:
        yield running


@pytest.fixture(scope="module")
def address(net: str, web: Container) -> Iterator[str]:
    """The website, seen through a proxy that adds a path prefix."""
    config = ROOT / "shop/web/tests/prefix.conf"
    with container(
        "prefix",
        *("--network", net, "--publish", "127.0.0.1::8080"),
        *("--volume", f"{config}:/etc/nginx/nginx.conf:ro"),
        "bms-shop-web:test",
    ) as proxy:
        proxy.wait_healthy()
        yield f"http://127.0.0.1:{proxy.port(8080)}/shop/run-1/"


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        chrome = playwright.chromium.launch(channel="chrome")
        yield chrome
        chrome.close()


@pytest.fixture(params=[(1200, 800), (360, 640)], ids=["desktop", "phone"])
def page(request: pytest.FixtureRequest, browser: Browser) -> Iterator[Page]:
    width, height = request.param
    opened = browser.new_page(viewport={"width": width, "height": height})
    problems: list[str] = []
    opened.on("pageerror", lambda error: problems.append(str(error)))
    yield opened
    opened.close()
    assert problems == []


def ip(running: Container) -> str:
    networks = "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}"
    return docker("inspect", "--format", networks, running.name)


def orders(db: ShopDb) -> int:
    with db.connect("shop_app") as conn:
        row = conn.execute("SELECT count(*) FROM orders").fetchone()
    assert row
    return int(row[0])


def result(page: Page) -> str:
    """The outcome, which must be on screen without scrolling."""
    outcome = page.locator("#outcome > div")
    expect(outcome).to_be_in_viewport(ratio=1)
    return outcome.get_attribute("class") or ""


@pytest.mark.usefixtures("api")
def test_visitor_adds_products_and_checks_out(page: Page, address: str, db: ShopDb) -> None:
    before = orders(db)
    page.goto(address)
    checkout = page.get_by_role("button", name="Check out")
    expect(checkout).to_be_disabled()
    page.get_by_role("button", name="Add Filter coffee").click()
    page.get_by_role("button", name="One more Filter coffee").click()
    page.get_by_role("button", name="Add Desk lamp").click()
    expect(page.locator("#total")).to_have_text("₹1,997")
    expect(checkout).to_be_in_viewport(ratio=1)
    checkout.click()

    expect(page.locator("#outcome")).to_contain_text(PAID)
    expect(page.locator("#outcome")).to_contain_text("₹1,997")
    assert result(page) == "outcome paid"
    assert orders(db) == before + 1
    expect(checkout).to_be_disabled()


@pytest.mark.usefixtures("api")
def test_page_fits_the_screen_and_buttons_are_big_enough(page: Page, address: str) -> None:
    page.goto(address)
    page.get_by_role("button", name="Add Filter coffee").click()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    for button in page.get_by_role("button").all():
        box = button.bounding_box()
        assert box
        assert box["width"] >= 44
        assert box["height"] >= 44
    assert page.evaluate("document.fonts.check('16px \"Anek Latin\"')")


@pytest.mark.usefixtures("api")
def test_blocked_checkout_shows_loading_then_failure_then_works(
    page: Page, address: str, db: ShopDb
) -> None:
    before = orders(db)
    page.goto(address)
    page.get_by_role("button", name="Add Ceramic mug").click()
    with db.connect("shop_app") as blocker, blocker.transaction():
        blocker.execute("LOCK TABLE orders IN ACCESS EXCLUSIVE MODE")
        page.get_by_role("button", name="Check out").click()
        expect(page.get_by_role("button", name="Checking out…")).to_be_disabled()
        expect(page.locator("#outcome")).to_contain_text("Placing your order…")
        assert result(page) == "outcome working"
        expect(page.get_by_role("button", name="One more Ceramic mug")).to_be_disabled()
        expect(page.locator("#outcome")).to_contain_text(FAILED)
        assert result(page) == "outcome failed"

    # A keyboard user can try again without moving through every product.
    expect(page.get_by_role("button", name="Check out")).to_be_focused()
    page.keyboard.press("Enter")
    expect(page.locator("#outcome")).to_contain_text(PAID)
    assert orders(db) == before + 1


@pytest.mark.usefixtures("api")
def test_retry_after_a_lost_answer_does_not_order_twice(
    page: Page, address: str, db: ShopDb
) -> None:
    before = orders(db)
    page.goto(address)
    page.get_by_role("button", name="Add Phone stand").click()

    def lose_answer(route: Route) -> None:
        route.fetch()
        route.abort()

    page.route("**/checkout", lose_answer, times=1)
    page.get_by_role("button", name="Check out").click()
    expect(page.locator("#outcome")).to_contain_text("Your order may have gone through.")
    page.get_by_role("button", name="Check out").click()
    expect(page.locator("#outcome")).to_contain_text("Your earlier try went through")
    assert orders(db) == before + 1


@pytest.mark.usefixtures("api")
def test_only_the_shop_calls_are_forwarded(web: Container) -> None:
    with httpx.Client(base_url=f"http://127.0.0.1:{web.port(8080)}") as shop:
        assert shop.get("/products").status_code == 200
        assert shop.get("/metrics").status_code == 404
        assert shop.get("/checkout").status_code == 403
        assert shop.post("/products").status_code == 403
        assert shop.post("/carts", content=b"x" * 5000).status_code == 413
        assert "default-src 'none'" in shop.get("/").headers["content-security-policy"]
    lines = [json.loads(line) for line in web.logs().splitlines()]
    assert all(set(line) == {"ts", "level", "service", "msg"} for line in lines)


def test_frozen_api_may_have_taken_the_order(page: Page, address: str, api: Container) -> None:
    """The API accepts the connection but never replies, so the page must not say it failed."""
    page.goto(address)
    page.get_by_role("button", name="Add Desk lamp").click()

    def freeze_then_send(route: Route) -> None:
        docker("pause", api.name)
        route.continue_()

    page.route("**/checkout", freeze_then_send, times=1)
    try:
        page.get_by_role("button", name="Check out").click()
        expect(page.locator("#outcome")).to_contain_text("may have gone through", timeout=9000)
    finally:
        docker("unpause", api.name)
    page.get_by_role("button", name="Check out").click()
    expect(page.locator("#outcome")).to_contain_text(PAID)


def test_page_survives_an_outage_and_follows_a_version_change(
    net: str, db: ShopDb, api: Container, address: str, browser: Browser
) -> None:
    """A release stops one API container and starts another with the same network name."""
    page = browser.new_page()
    page.goto(address)
    expect(page.get_by_role("button", name="Add Gel pens")).to_be_visible()
    old_address = ip(api)
    docker("stop", "--time", "2", api.name)
    try:
        page.goto(address)
        expect(page.locator("#board-note")).to_contain_text("The shop is not available right now.")
        # Something else takes the old address, so v2 is sure to get a new one.
        with (
            container("holder", "--network", net, "bms-shop-web:test"),
            shop_api(net, db, *API, version="v2") as bad,
        ):
            assert ip(bad) != old_address
            bad.wait_healthy(20)
            time.sleep(1)  # the website asks for the new address every second
            page.get_by_role("button", name="Load products again").click()
            page.get_by_role("button", name="Add Gel pens").click()
            page.get_by_role("button", name="Check out").click()
            expect(page.locator("#outcome")).to_contain_text("Something went wrong.")
    finally:
        docker("start", api.name)
        api.wait_healthy(20)
        page.close()
