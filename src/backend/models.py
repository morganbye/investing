"""Shared backend data models."""

from datetime import date
from decimal import Decimal

from pydantic import BaseModel


class DailyPrice(BaseModel):
    ticker: str
    trade_date: date
    quote_currency: str
    open_price: Decimal | None
    high_price: Decimal | None
    low_price: Decimal | None
    close_price: Decimal
    adjusted_close: Decimal | None
    volume: int | None
    dividend_per_share: Decimal | None
    capital_gain_per_share: Decimal | None
    split_ratio: float | None
    fetch_date: date


class TransformPoint(BaseModel):
    ticker: str
    trade_date: date
    value: Decimal
