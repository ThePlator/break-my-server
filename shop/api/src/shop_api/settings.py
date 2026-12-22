import os
from dataclasses import dataclass

# v2 is the bad release: its checkout writes to a column that does not exist.
ORDER_AMOUNT_COLUMNS = {"v1": "amount_paise", "v2": "total_paise"}


@dataclass(frozen=True)
class Settings:
    """The database address and login come from the standard PG* variables."""

    startup_seconds: float = 11
    pool_size: int = 5
    checkout_timeout_ms: int = 2500
    flag_check_seconds: float = 2
    # Fills the 256 MB container in about 75 s at 10 carts a second (LLD section 5).
    leak_bytes_per_cart: int = 270_000
    order_amount_column: str = "amount_paise"

    @classmethod
    def from_env(cls) -> Settings:
        env = os.environ
        return cls(
            startup_seconds=float(env.get("SHOP_STARTUP_SECONDS", cls.startup_seconds)),
            leak_bytes_per_cart=int(env.get("SHOP_LEAK_BYTES_PER_CART", cls.leak_bytes_per_cart)),
            order_amount_column=ORDER_AMOUNT_COLUMNS[env.get("SHOP_VERSION", "v1")],
        )
