"""Business configuration loaded from config/pipeline.yaml.

Anything an analyst might need to change (file names, exchange rates, thresholds)
lives in the YAML file, not in code.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import yaml
from pydantic import BaseModel, Field, field_validator


class SourceConfig(BaseModel):
    file: str
    key: str  # natural key column(s), used for de-duplication and upserts
    columns: list[str]  # expected header, in order


class FxRate(BaseModel):
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    valid_from: date
    rate_to_kes: Decimal = Field(gt=0)
    source: str


class Thresholds(BaseModel):
    # A lead belongs to the first intake starting at least this many days after it was created
    intake_lead_days: int = Field(ge=0)
    # The newest source record may be at most this many days older than "today"
    freshness_max_days: int = Field(gt=0)


class PipelineConfig(BaseModel):
    sources: dict[str, SourceConfig]
    fx_rates: list[FxRate]
    thresholds: Thresholds

    @field_validator("fx_rates")
    @classmethod
    def _kes_is_one(cls, rates: list[FxRate]) -> list[FxRate]:
        if any(r.currency == "KES" and r.rate_to_kes != 1 for r in rates):
            raise ValueError("KES rate to KES must be 1")
        return rates

    def fx_rate(self, currency: str, on: date) -> Decimal:
        """KES for one unit of `currency` on date `on`: the latest rate valid on or before it."""
        candidates = [r for r in self.fx_rates if r.currency == currency and r.valid_from <= on]
        if not candidates:
            raise KeyError(f"No {currency} rate on or before {on}")
        return max(candidates, key=lambda r: r.valid_from).rate_to_kes


def load_config(path: Path) -> PipelineConfig:
    with path.open(encoding="utf-8") as f:
        return PipelineConfig.model_validate(yaml.safe_load(f))
