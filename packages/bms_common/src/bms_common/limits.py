"""The limits in `config/limits.yaml` (LLD section 3)."""

from pathlib import Path
from typing import Self

import yaml
from pydantic import BaseModel, ConfigDict, PositiveFloat, PositiveInt, model_validator


class HealthLimits(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    order_interval_s: PositiveFloat
    order_timeout_s: PositiveFloat
    fails_to_alert: PositiveInt
    alert_wait_s: PositiveFloat
    passes_to_ready: PositiveInt
    recovery_wait_s: PositiveFloat
    verify_orders: PositiveInt
    silence_limit_s: PositiveFloat
    leak_carts_per_s: PositiveFloat

    @model_validator(mode="after")
    def orders_never_overlap(self) -> Self:
        if self.order_timeout_s >= self.order_interval_s:
            raise ValueError("order_timeout_s must be less than order_interval_s")
        return self


class Limits(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    health: HealthLimits


def load_limits(path: Path) -> Limits:
    return Limits.model_validate(yaml.safe_load(path.read_text()))
