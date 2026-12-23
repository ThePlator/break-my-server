"""One sandbox, as the injector sees it: its database, its API and its containers."""

from dataclasses import dataclass, field

import httpx
from psycopg import AsyncConnection

DOCKER_API = "/v1.44"


@dataclass(frozen=True)
class Shop:
    sandbox_id: str
    password: str = field(repr=False)
    docker: httpx.AsyncClient
    api: httpx.AsyncClient

    @classmethod
    def open(cls, sandbox_id: str, password: str) -> Shop:
        socket = httpx.AsyncHTTPTransport(uds="/var/run/docker.sock")
        return cls(
            sandbox_id,
            password,
            docker=httpx.AsyncClient(transport=socket, base_url="http://docker", timeout=30),
            # Test orders give up after 3 s, and this looks like one.
            api=httpx.AsyncClient(base_url=f"http://api-{sandbox_id}:8000", timeout=3),
        )

    def _container(self, service: str) -> str:
        return f"{DOCKER_API}/containers/bms-sbx-{self.sandbox_id}-{service}"

    async def connect(self) -> AsyncConnection:
        """Log in as the shop does, so this session looks like any other shop session."""
        return await AsyncConnection.connect(
            host=f"bms-sbx-{self.sandbox_id}-db",
            dbname="shop",
            user="shop_app",
            password=self.password,
            application_name="shop-api",
            connect_timeout=5,
            autocommit=True,
        )

    async def container(self, service: str, change: str) -> None:
        """Start, stop or restart a container. Already being in that state is fine."""
        wait = {} if change == "start" else {"t": 2}
        reply = await self.docker.post(f"{self._container(service)}/{change}", params=wait)
        reply.raise_for_status() if reply.status_code != 304 else None

    async def is_running(self, service: str) -> bool:
        reply = await self.docker.get(f"{self._container(service)}/json")
        return bool(reply.raise_for_status().json()["State"]["Running"])

    async def add_cart(self) -> dict[str, str]:
        reply = await self.api.post("/carts", json={"items": [{"product_id": 1, "qty": 1}]})
        cart: dict[str, str] = reply.raise_for_status().json()
        return cart

    async def check_out(self, cart: dict[str, str]) -> int:
        return (await self.api.post("/checkout", json=cart)).status_code
