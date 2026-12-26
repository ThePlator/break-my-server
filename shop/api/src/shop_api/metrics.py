import logging
import time

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, ProcessCollector
from psycopg_pool import AsyncConnectionPool
from starlette.types import ASGIApp, Message, Receive, Scope, Send

log = logging.getLogger("shop_api")

KNOWN_METHODS = {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"}
QUIET_PATHS = {"/healthz", "/metrics"}


class Metrics:
    def __init__(self) -> None:
        self.registry = CollectorRegistry()
        ProcessCollector(registry=self.registry)  # memory, read from /proc
        self.requests = Counter(
            "shop_http_requests",
            "Finished requests",
            ["method", "route", "status"],
            registry=self.registry,
        )
        self.seconds = Histogram(
            "shop_http_request_seconds",
            "Time to answer a request",
            ["route"],
            buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2, 2.5, 3, 5),
            registry=self.registry,
        )
        self.orders = Counter("shop_orders", "Orders placed", registry=self.registry)
        self.connections = Gauge(
            "shop_db_connections_in_use",
            "Database connections busy with a request",
            ["pool"],
            registry=self.registry,
        )

    def watch(self, pool: AsyncConnectionPool) -> None:
        def in_use() -> float:
            stats = pool.get_stats()
            return stats.get("pool_size", 0) - stats.get("pool_available", 0)

        self.connections.labels(pool.name).set_function(in_use)


class RequestLog:
    """Counts, times and logs each request."""

    def __init__(self, app: ASGIApp, metrics: Metrics) -> None:
        self.app = app
        self.metrics = metrics

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] in QUIET_PATHS:
            await self.app(scope, receive, send)
            return

        status = 500
        started = time.perf_counter()

        async def note_status(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, note_status)
        finally:
            seconds = time.perf_counter() - started
            # Unknown paths and methods share one label, so visitors cannot create endless series.
            method = scope["method"] if scope["method"] in KNOWN_METHODS else "other"
            route = getattr(scope.get("route"), "path", "unmatched")
            self.metrics.requests.labels(method, route, status).inc()
            self.metrics.seconds.labels(route).observe(seconds)
            log.log(
                logging.ERROR if status >= 500 else logging.INFO,
                "%s %s %d in %d ms",
                scope["method"],
                scope["path"],
                status,
                seconds * 1000,
            )
