"""Historical market prices from Yahoo Finance via yfinance."""

import logging
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from math import isfinite

import yfinance

from .data_provider import DataProvider, ProviderConfigurationError, ProviderSettings
from .historical_prices import HistoricalPriceRequest, HistoricalPrices, PriceBar

logger = logging.getLogger(__name__)

_INTERVALS = frozenset("1m 2m 5m 15m 30m 60m 90m 1h 1d 5d 1wk 1mo 3mo".split())
_PERIODS = frozenset("1d 5d 1mo 3mo 6mo 1y 2y 5y 10y ytd max".split())


@dataclass(frozen=True)
class YahooListing:
    exchange: str
    timezone: str
    currency: str
    instrument_type: str
    regular_close: datetime | None = None


def _action(row, column: str) -> float | None:
    value = row.get(column, 0)
    return float(value) if value and isfinite(value) else None


class YFinanceProvider(DataProvider[HistoricalPriceRequest, HistoricalPrices]):
    def __init__(self, settings: ProviderSettings) -> None:
        super().__init__(settings)
        interval = settings.options.get("interval", "1d")
        period = settings.options.get("period", "1mo")
        timeout = settings.options.get("timeout", 10)
        if not isinstance(interval, str) or interval not in _INTERVALS:
            raise ProviderConfigurationError("Invalid yfinance default interval.")
        if not isinstance(period, str) or period not in _PERIODS:
            raise ProviderConfigurationError("Invalid yfinance default period.")
        if type(timeout) not in (int, float) or not isfinite(timeout) or timeout <= 0:
            raise ProviderConfigurationError("yfinance timeout must be a positive number.")
        self.interval = interval
        self.period = period
        self.timeout = timeout

    def fetch(self, request: HistoricalPriceRequest) -> HistoricalPrices:
        """Return bars keyed by symbol, propagating upstream request failures."""
        return {symbol: bars for symbol, bars, _ in self._fetch(request)}

    def fetch_with_listings(
        self, request: HistoricalPriceRequest
    ) -> Iterator[tuple[str, list[PriceBar], YahooListing]]:
        """Return bars and Yahoo's listing metadata from the same history request."""
        for symbol, bars, ticker in self._fetch(request):
            if not bars:
                continue
            metadata = ticker.get_history_metadata()
            regular_close = metadata.get("currentTradingPeriod", {}).get("regular", {}).get("end")
            if isinstance(regular_close, int):
                regular_close = datetime.fromtimestamp(regular_close, UTC)
            if not isinstance(regular_close, datetime) or regular_close.utcoffset() is None:
                regular_close = None
            try:
                listing = YahooListing(
                    exchange=metadata["exchangeName"],
                    timezone=metadata["exchangeTimezoneName"],
                    currency=metadata["currency"],
                    instrument_type=metadata["instrumentType"],
                    regular_close=regular_close,
                )
            except KeyError as error:
                raise ValueError(f"Yahoo Finance omitted {error.args[0]} for {symbol}.") from error
            yield symbol, bars, listing

    def _fetch(
        self, request: HistoricalPriceRequest
    ) -> Iterator[tuple[str, list[PriceBar], yfinance.Ticker]]:
        interval = self.interval if request.interval is None else request.interval
        if interval not in _INTERVALS:
            raise ValueError(f"Unsupported yfinance interval {interval!r}.")

        period = request.period
        if request.start is None and request.end is None and period is None:
            period = self.period
        if period is not None and period not in _PERIODS:
            raise ValueError(f"Unsupported yfinance period {period!r}.")

        start = request.start.isoformat() if request.start is not None else None
        end = request.end.isoformat() if request.end is not None else None
        for index, symbol in enumerate(request.tickers, start=1):
            logger.info("Fetching %s (%d/%d)", symbol, index, len(request.tickers))
            ticker = yfinance.Ticker(symbol)
            history = ticker.history(
                start=start,
                end=end,
                period=period,
                interval=interval,
                auto_adjust=False,
                actions=True,
                timeout=self.timeout,
                raise_errors=True,
            )
            bars = []
            for timestamp, row in history.iterrows():
                if not all(isfinite(row[column]) for column in ("Open", "High", "Low", "Close")):
                    continue
                adjusted_close = row.get("Adj Close", float("nan"))
                volume = row.get("Volume", float("nan"))
                bars.append(
                    PriceBar(
                        timestamp=timestamp.to_pydatetime(),
                        open=float(row["Open"]),
                        high=float(row["High"]),
                        low=float(row["Low"]),
                        close=float(row["Close"]),
                        adjusted_close=float(adjusted_close) if isfinite(adjusted_close) else None,
                        volume=int(volume) if isfinite(volume) else None,
                        dividend_per_share=_action(row, "Dividends"),
                        capital_gain_per_share=_action(row, "Capital Gains"),
                        split_ratio=_action(row, "Stock Splits"),
                    )
                )
            yield symbol, bars, ticker
