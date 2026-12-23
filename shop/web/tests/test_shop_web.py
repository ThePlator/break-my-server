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
    if page.get_by_role("button", name="See bill").is_visible():
        page.get_by_role("button", name="See bill").click()
    expect(page.get_by_role("button", name="Remove Filter coffee")).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    for button in page.get_by_role("button").all():
        box = button.bounding_box()
        assert box
        assert box["width"] >= 44
        assert box["height"] >= 44
    assert page.evaluate("document.fonts.check('16px \"Anek Latin\"')")


@pytest.mark.usefixtures("api")
def test_every_product_has_its_own_drawing_and_shelf(page: Page, address: str) -> None:
    """The page knows the seed products by ID, so this fails if the two drift apart."""
    page.goto(address)
    products = page.locator(".product")
    expect(products).to_have_count(12)
    used = page.locator(".product use").evaluate_all("all => all.map(u => u.getAttribute('href'))")
    drawings = page.evaluate("fetch('goods.svg').then(reply => reply.text())")
    assert len(set(used)) == 12
    assert all(f'<symbol id="{href.removeprefix("goods.svg#")}"' in drawings for href in used)
    assert "goods.svg#parcel" not in used
    sizes = "all => all.map(use => use.getBBox().width)"
    assert all(size > 0 for size in page.locator(".product use").evaluate_all(sizes))

    on_shelves = 0
    for kind in ("Tea and coffee", "Desk", "Home and travel"):
        button = page.get_by_role("button", name=kind, exact=True)
        button.click()
        expect(button).to_have_attribute("aria-pressed", "true")
        on_shelves += products.filter(visible=True).count()
    assert on_shelves == 12


@pytest.mark.usefixtures("api")
def test_visitor_searches_the_shelves(page: Page, address: str) -> None:
    page.goto(address)
    shown = page.locator(".product").filter(visible=True)
    search = page.get_by_role("searchbox", name="Find a product")
    search.fill("MUG")
    expect(shown).to_have_count(1)
    expect(shown).to_contain_text("Ceramic mug")
    search.fill("<b>tv</b>")
    expect(shown).to_have_count(0)
    expect(page.get_by_text("Nothing called “<b>tv</b>” in the shop.")).to_be_visible()
    page.get_by_role("button", name="Show everything").click()
    expect(shown).to_have_count(12)
    expect(search).to_be_focused()


@pytest.mark.usefixtures("api")
def test_visitor_changes_the_bill(page: Page, address: str) -> None:
    page.goto(address)
    total = page.locator("#total")
    page.locator(".shelf").first.click()  # the drawing itself: Filter coffee
    page.get_by_role("button", name="Add Desk lamp").click()
    expect(total).to_have_text("₹1,648")
    if page.get_by_role("button", name="See bill").is_visible():
        page.get_by_role("button", name="See bill").click()
    page.get_by_role("button", name="Remove Filter coffee").click()
    expect(total).to_have_text("₹1,299")
    expect(page.get_by_role("button", name="Remove Desk lamp")).to_be_focused()
    page.get_by_role("button", name="Clear bill").click()
    expect(total).to_have_text("₹0")
    expect(page.get_by_role("button", name="Check out")).to_be_disabled()
    expect(page.get_by_role("button", name="Pick three for me")).to_be_focused()


@pytest.mark.usefixtures("api")
def test_visitor_orders_a_picked_bill_twice(page: Page, address: str, db: ShopDb) -> None:
    before = orders(db)
    page.goto(address)
    pick = page.get_by_role("button", name="Pick three for me")
    box = pick.bounding_box()
    assert box
    pick.click()
    # A second tap in the same place must not check out a bill nobody has read.
    page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    expect(page.locator("#outcome")).to_be_empty()
    page.get_by_role("button", name="Check out").focus()
    expect(page.locator(".line")).to_have_count(3)
    total = page.locator("#total").inner_text()
    page.keyboard.press("Enter")
    expect(page.locator("#outcome")).to_contain_text(PAID)
    page.get_by_role("button", name="Same again").click()
    expect(page.locator("#total")).to_have_text(total)
    expect(page.locator("#outcome")).to_be_empty()
    page.keyboard.press("Enter")
    expect(page.locator("#outcome")).to_contain_text(PAID)
    if page.get_by_role("button", name="See bill").is_visible():
        page.get_by_role("button", name="See bill").click()
    expect(page.locator("#orders li").filter(visible=True)).to_have_count(2)
    assert orders(db) == before + 2


@pytest.mark.usefixtures("api")
def test_a_long_bill_keeps_the_checkout_in_view(page: Page, address: str) -> None:
    page.goto(address)
    expect(page.locator(".add")).to_have_count(12)  # all() does not wait for the products
    for add in page.locator(".add").all():
        add.click()
    expect(page.locator(".line")).to_have_count(12)
    page.evaluate("scrollTo(0, 0)")
    if page.get_by_role("button", name="See bill").is_visible():
        page.get_by_role("button", name="See bill").click()
    expect(page.get_by_role("button", name="Check out")).to_be_in_viewport(ratio=1)
    page.get_by_role("button", name="Check out").click()
    expect(page.locator("#outcome")).to_contain_text(PAID)
    assert result(page) == "outcome paid"
    if page.get_by_role("button", name="See bill").is_visible():
        page.get_by_role("button", name="See bill").click()
        expect(page.get_by_role("heading", name="Your bill")).to_be_in_viewport(ratio=1)
        expect(page.get_by_role("heading", name="Paid orders")).to_be_in_viewport(ratio=1)


@pytest.mark.usefixtures("api")
def test_keyboard_focus_is_never_under_the_bill(page: Page, address: str) -> None:
    page.goto(address)
    adds = page.locator(".add")
    expect(adds).to_have_count(12)
    adds.first.focus()
    uncovered = """button => {
      const box = button.getBoundingClientRect();
      const top = document.elementFromPoint(box.x + box.width / 2, box.bottom - 2);
      return button === document.activeElement && button === top;
    }"""
    for number in range(1, 12):
        page.keyboard.press("Tab")
        assert adds.nth(number).evaluate(uncovered), number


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
        assert page.locator("#shop").get_attribute("class") == "shop"  # the shutter is down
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
