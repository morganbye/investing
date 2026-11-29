"""Provider-independent historical price queries and OHLCV bars."""

from dataclasses import dataclass
from datetime import date, datetime


@dataclass(frozen=True)
class HistoricalPriceRequest:
    """Request a lookback period or a date range with an exclusive end."""

    tickers: tuple[str, ...]
    start: date | None = None
    end: date | None = None
    period: str | None = None
    interval: str | None = None

    def __post_init__(self) -> None:
        if isinstance(self.tickers, str) or not self.tickers:
            raise ValueError("Supply one or more ticker symbols as a sequence.")
        tickers = tuple(ticker.strip().upper() for ticker in self.tickers)
        if any(not ticker or "," in ticker or len(ticker.split()) != 1 for ticker in tickers):
            raise ValueError("Each ticker must be a single nonempty symbol.")
        object.__setattr__(self, "tickers", tuple(dict.fromkeys(tickers)))

        if self.period is not None and (self.start is not None or self.end is not None):
            raise ValueError("Supply either a period or date bounds.")
        if self.start is not None and self.end is not None and self.start >= self.end:
            raise ValueError("Start must precede the exclusive end date.")


@dataclass(frozen=True)
class PriceBar:
    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    adjusted_close: float | None
    volume: int | None
    dividend_per_share: float | None = None
    capital_gain_per_share: float | None = None
    split_ratio: float | None = None


type HistoricalPrices = dict[str, list[PriceBar]]
