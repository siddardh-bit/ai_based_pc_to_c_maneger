"""Typed HTTP contracts for the stateless simulation MVP."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    field_serializer,
    field_validator,
    model_validator,
)

_DECIMAL_STRING = re.compile(r"(?:0|[1-9][0-9]*)(?:\.[0-9]+)?\Z")
_MAX_PRICE_LENGTH = 64


def _parse_nonnegative_decimal_string(value: object) -> Decimal:
    if not isinstance(value, str):
        raise ValueError("must be a nonnegative decimal string")
    if len(value) > _MAX_PRICE_LENGTH or not _DECIMAL_STRING.fullmatch(value):
        raise ValueError("must be a nonnegative decimal string of at most 64 characters")
    try:
        parsed = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError("must be a valid decimal string") from exc
    if not parsed.is_finite() or parsed < 0:
        raise ValueError("must be a finite nonnegative decimal string")
    return parsed


PricePerKwh = Annotated[
    Decimal,
    BeforeValidator(_parse_nonnegative_decimal_string, json_schema_input_type=str),
]
NonNegativeInt = Annotated[StrictInt, Field(ge=0)]
NonNegativeWh = NonNegativeInt
ResourceId = Annotated[str, Field(min_length=1, max_length=128)]


def format_decimal(value: Decimal) -> str:
    """Return a plain decimal string without exponent notation or redundant zeros."""
    formatted = format(value, "f")
    if "." in formatted:
        formatted = formatted.rstrip("0").rstrip(".")
    return formatted or "0"


class StrictRequestModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class BuyerInput(StrictRequestModel):
    buyer_id: ResourceId
    essential_wh: NonNegativeWh
    flexible_wh: NonNegativeWh


class OfferInput(StrictRequestModel):
    offer_id: ResourceId
    provider_id: ResourceId
    available_wh: NonNegativeWh
    price_per_kwh: PricePerKwh
    partial_allowed: StrictBool

    @field_serializer("price_per_kwh", when_used="json")
    def serialize_price(self, value: Decimal) -> str:
        return format_decimal(value)


class GridFallbackInput(StrictRequestModel):
    enabled: StrictBool
    max_wh: NonNegativeWh
    price_per_kwh: PricePerKwh

    @field_serializer("price_per_kwh", when_used="json")
    def serialize_price(self, value: Decimal) -> str:
        return format_decimal(value)


class SimulationClearRequest(StrictRequestModel):
    interval_start: datetime
    currency_code: Literal["SIM"]
    buyers: list[BuyerInput]
    offers: list[OfferInput]
    grid_fallback: GridFallbackInput
    platform_fee_per_kwh: PricePerKwh

    @field_validator("interval_start", mode="before")
    @classmethod
    def require_timestamp_string(cls, value: object) -> object:
        if not isinstance(value, str):
            raise ValueError("interval_start must be an ISO 8601 timestamp string")
        return value

    @field_validator("interval_start")
    @classmethod
    def require_utc_quarter_hour(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() != timedelta(0):
            raise ValueError("interval_start must be timezone-aware UTC")
        if value.minute % 15 != 0 or value.second != 0 or value.microsecond != 0:
            raise ValueError("interval_start must align to a 15-minute boundary")
        return value.astimezone(timezone.utc)

    @field_serializer("platform_fee_per_kwh", when_used="json")
    def serialize_platform_fee(self, value: Decimal) -> str:
        return format_decimal(value)

    @model_validator(mode="after")
    def require_unique_ids(self) -> SimulationClearRequest:
        buyer_ids = [buyer.buyer_id for buyer in self.buyers]
        if len(set(buyer_ids)) != len(buyer_ids):
            raise ValueError("buyer_id values must be unique within a request")

        offer_ids = [offer.offer_id for offer in self.offers]
        if len(set(offer_ids)) != len(offer_ids):
            raise ValueError("offer_id values must be unique within a request")
        return self


class PeerAllocation(StrictRequestModel):
    offer_id: str
    buyer_id: str
    energy_wh: NonNegativeWh
    clearing_price_per_kwh: Decimal
    amount_minor: NonNegativeInt

    @field_serializer("clearing_price_per_kwh", when_used="json")
    def serialize_clearing_price(self, value: Decimal) -> str:
        return format_decimal(value)


class GridAllocation(StrictRequestModel):
    buyer_id: str
    energy_wh: NonNegativeWh
    tariff_per_kwh: Decimal
    amount_minor: NonNegativeInt

    @field_serializer("tariff_per_kwh", when_used="json")
    def serialize_tariff(self, value: Decimal) -> str:
        return format_decimal(value)


class SimulationClearResponse(StrictRequestModel):
    simulation_only: Literal[True] = True
    interval_start: datetime
    currency_code: Literal["SIM"]
    peer_allocations: list[PeerAllocation]
    grid_allocations: list[GridAllocation]
    essential_unmet_wh: NonNegativeWh
    flexible_curtailed_wh: NonNegativeWh
    platform_fee_minor: NonNegativeInt
    total_cost_minor: NonNegativeInt
    decision_reasons: list[str]
