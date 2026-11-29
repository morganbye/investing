"""On-demand transformations of market data."""

from abc import ABC, abstractmethod
from collections import deque
from collections.abc import Iterable
from decimal import Decimal
from operator import attrgetter

from .models import DailyPrice, TransformPoint


class Transformer[InputT, ResultT](ABC):
    @abstractmethod
    def transform(self, data: Iterable[InputT]) -> list[ResultT]:
        """Compute results from the supplied observations."""
        raise NotImplementedError


class MovingAverage(Transformer[DailyPrice, TransformPoint]):
    """Trailing simple moving average of closing prices for each ticker."""

    def __init__(self, days: int):
        if days < 1:
            raise ValueError("Days must be positive.")
        self.days = days

    @property
    def lookback(self) -> int:
        """Number of observations needed before the first output date."""
        return self.days - 1

    def transform(self, data: Iterable[DailyPrice]) -> list[TransformPoint]:
        results = []
        ticker = None
        window: deque[Decimal] = deque()
        total = Decimal(0)
        for price in sorted(data, key=attrgetter("ticker", "trade_date")):
            if price.ticker != ticker:
                ticker = price.ticker
                window.clear()
                total = Decimal(0)

            if len(window) == self.days:
                total -= window.popleft()
            window.append(price.close_price)
            total += price.close_price
            if len(window) == self.days:
                results.append(TransformPoint(
                    ticker=price.ticker,
                    trade_date=price.trade_date,
                    value=total / self.days,
                ))
        return results
