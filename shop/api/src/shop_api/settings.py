import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    """The database address and login come from the standard PG* variables."""

    startup_seconds: float = 11
    pool_size: int = 5
    checkout_timeout_ms: int = 2500

    @classmethod
    def from_env(cls) -> Settings:
        return cls(startup_seconds=float(os.environ.get("SHOP_STARTUP_SECONDS", "11")))
