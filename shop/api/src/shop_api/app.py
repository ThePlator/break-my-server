import asyncio
import logging
import time
from collections.abc import AsyncIterator, Coroutine
from contextlib import asynccontextmanager
from typing import Annotated
from uuid import UUID

import psycopg
from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from psycopg_pool import PoolTimeout
from pydantic import AfterValidator, BaseModel, Field
from starlette.exceptions import HTTPException

from shop_api import LAUNCHED, db
from shop_api.cart_cache import CartCache
from shop_api.metrics import Metrics, RequestLog
from shop_api.settings import Settings

log = logging.getLogger("shop_api")

# Test orders give up after 3 s, so every reply must come before that.
DEADLINE_SECONDS = 2.9
TOO_SLOW = "The shop is taking too long. Please try again."


class DeadlineError(Exception):
    pass


async def in_time[T](work: Coroutine[None, None, T]) -> T:
    """Stop waiting at the deadline, even if the database no longer answers at all.

    `asyncio.timeout` is not enough: cancelling a query waits for the database too.
    """
    task = asyncio.ensure_future(work)
    done, _ = await asyncio.wait({task}, timeout=DEADLINE_SECONDS)
    if not done:
        task.cancel()
        raise DeadlineError
    return task.result()


class Product(BaseModel):
    id: int
    name: str
    price_paise: int


class CartItem(BaseModel):
    product_id: int = Field(ge=1, le=2**31 - 1)
    qty: int = Field(ge=1, le=10)


def no_repeats(items: list[CartItem]) -> list[CartItem]:
    if len({item.product_id for item in items}) != len(items):
        raise ValueError("each product may appear only once")
    return items


class NewCart(BaseModel):
    items: Annotated[list[CartItem], Field(min_length=1, max_length=12), AfterValidator(no_repeats)]


class Cart(BaseModel):
    cart_id: UUID


class Order(BaseModel):
    order_id: int
    amount_paise: int


def failure(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status)


def add_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, error: RequestValidationError) -> JSONResponse:
        first = error.errors()[0]
        where = ".".join(str(part) for part in first["loc"])
        return failure(422, "invalid_request", f"{where}: {first['msg']}")

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, error: HTTPException) -> JSONResponse:
        code = "not_found" if error.status_code == 404 else "http_error"
        response = failure(error.status_code, code, str(error.detail))
        response.headers.update(error.headers or {})
        return response

    @app.exception_handler(db.CartNotFoundError)
    async def no_cart(request: Request, error: db.CartNotFoundError) -> JSONResponse:
        return failure(404, "cart_not_found", "This cart does not exist or was already ordered.")

    @app.exception_handler(db.UnknownProductError)
    async def no_product(request: Request, error: db.UnknownProductError) -> JSONResponse:
        return failure(422, "unknown_product", "One of these products does not exist.")

    @app.exception_handler(DeadlineError)
    async def too_slow(request: Request, error: DeadlineError) -> JSONResponse:
        path = request.url.path
        log.error("%s %s failed: no answer from the database in time", request.method, path)
        return failure(503, "timeout", TOO_SLOW)

    @app.exception_handler(psycopg.Error)
    async def database_error(request: Request, error: psycopg.Error) -> JSONResponse:
        reason = error.diag.message_primary or str(error)
        details = " ".join([reason, *getattr(error, "__notes__", [])])
        log.error("%s %s failed: %s", request.method, request.url.path, details)
        # Customers never see database details. Those are only in the log.
        if isinstance(error, psycopg.errors.QueryCanceled | PoolTimeout):
            return failure(503, "timeout", TOO_SLOW)
        if isinstance(error, psycopg.OperationalError):
            return failure(503, "unavailable", "The shop is not available right now.")
        return failure(500, "internal", "Something went wrong.")


def create_app(settings: Settings) -> FastAPI:
    pools = db.Pools.create(settings)
    metrics = Metrics()
    cart_cache = CartCache(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        log.info("loading the catalogue")
        await pools.open()
        metrics.watch(pools.browse)
        metrics.watch(pools.checkout)
        flag_task = asyncio.create_task(cart_cache.follow_flag(pools.browse))
        # The port opens only after this, so a restart is always long enough for
        # test orders to notice (LLD section 8).
        await asyncio.sleep(max(0, LAUNCHED + settings.startup_seconds - time.monotonic()))
        log.info("ready")
        try:
            yield
        finally:
            flag_task.cancel()
            await pools.close()

    app = FastAPI(title="Shop", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(RequestLog, metrics=metrics)
    add_error_handlers(app)

    @app.get("/products")
    async def products() -> list[Product]:
        async def work() -> list[Product]:
            async with pools.browse.connection() as conn:
                return [Product.model_validate(row) for row in await db.list_products(conn)]

        return await in_time(work())

    @app.post("/carts", status_code=201)
    async def create_cart(cart: NewCart) -> Cart:
        items = [(item.product_id, item.qty) for item in cart.items]

        async def work() -> Cart:
            async with pools.browse.connection() as conn:
                return Cart(cart_id=await db.create_cart(conn, items))

        created = await in_time(work())
        cart_cache.add_cart()
        return created

    @app.post("/checkout")
    async def checkout(cart: Cart) -> Order:
        async def work() -> tuple[int, int]:
            async with pools.checkout.connection() as conn:
                return await db.place_order(conn, cart.cart_id, settings.order_amount_column)

        order_id, amount_paise = await in_time(work())
        metrics.orders.inc()
        return Order(order_id=order_id, amount_paise=amount_paise)

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/metrics")
    async def read_metrics() -> Response:
        return Response(generate_latest(metrics.registry), media_type=CONTENT_TYPE_LATEST)

    return app
