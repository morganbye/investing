"""Common inputs and results for daily-close alert rules."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

from ..models import DailyPrice
from ..transformers import MovingAverage


ExitDirection = Literal["above", "below"]


class Heartbeat(BaseModel):
    trade_date: date
    support: Decimal
    resistance: Decimal
    exit_direction: ExitDirection | None = None


class Watch(BaseModel):
    ticker: str
    rule: str
    as_of: date | None = None
    close: Decimal | None = None
    sma20: Decimal | None = None
    sma50: Decimal | None = None
    sma200: Decimal | None = None
    ready: bool = False
    alerts: list[date] = Field(default_factory=list)
    heartbeat: Heartbeat | None = None
    heartbeat_exits: dict[date, ExitDirection] = Field(default_factory=dict)


@dataclass
class TickerHistory:
    ticker: str
    bars: list[DailyPrice]
    _averages: dict[int, dict[date, Decimal]] = field(default_factory=dict, init=False)

    def sma(self, days: int) -> dict[date, Decimal]:
        if days not in self._averages:
            self._averages[days] = {
                point.trade_date: point.value for point in MovingAverage(days).transform(self.bars)
            }
        return self._averages[days]


class AlertRule(ABC):
    """Evaluate a single rule against one ticker's chronological closes."""

    def evaluate(self, name: str, history: TickerHistory, since: date) -> Watch:
        latest = history.bars[-1] if history.bars else None
        watch = Watch(ticker=history.ticker, rule=name)
        if latest is not None:
            watch.as_of = latest.trade_date
            watch.close = latest.close_price
            watch.sma20 = history.sma(20).get(latest.trade_date)
            watch.sma200 = history.sma(200).get(latest.trade_date)
            self.scan(history, since, watch)
        return watch

    @abstractmethod
    def scan(self, history: TickerHistory, since: date, watch: Watch) -> None:
        """Populate rule-specific readings and dated alerts."""
