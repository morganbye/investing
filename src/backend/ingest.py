"""Shared ingestion entry points for daily prices."""

import logging
from datetime import UTC, date, datetime, timedelta
from threading import Lock

from .db.daily_prices import upsert_yahoo_daily_prices
from .db.duckdb import DuckDBStorage
from .providers.data_provider import ProviderSettings, load_provider_settings
from .providers.historical_prices import HistoricalPriceRequest
from .providers.yahoo_finance import YFinanceProvider

logger = logging.getLogger(__name__)
_write_lock = Lock()


def configured_sector_etfs(settings: ProviderSettings) -> list[dict[str, str]]:
    sector_etfs = settings.options.get("sector_etfs")
    if not isinstance(sector_etfs, list) or not sector_etfs or any(
        not isinstance(etf, dict)
        or not isinstance(etf.get("yahoo_symbol"), str)
        or ("us_equivalent" in etf and (
            not isinstance(etf["us_equivalent"], str) or not etf["us_equivalent"].strip()
        ))
        for etf in sector_etfs
    ):
        raise ValueError("Configure sector_etfs with Yahoo Finance symbols in providers.toml.")
    return sector_etfs


def configured_watchlist(settings: ProviderSettings) -> list[dict[str, str]]:
    proxies = settings.options.get("watchlist_proxies", [])
    if not isinstance(proxies, list) or any(
        not isinstance(proxy, dict)
        or not isinstance(proxy.get("yahoo_symbol"), str)
        or not proxy["yahoo_symbol"].strip()
        or not isinstance(proxy.get("sector"), str)
        or not proxy["sector"].strip()
        or not isinstance(proxy.get("us_equivalent"), str)
        or not proxy["us_equivalent"].strip()
        for proxy in proxies
    ):
        raise ValueError("Configure watchlist_proxies with Canadian and U.S. symbols and labels.")
    return configured_sector_etfs(settings) + proxies


def configured_sector_tickers(settings: ProviderSettings) -> tuple[str, ...]:
    return tuple(etf["yahoo_symbol"] for etf in configured_sector_etfs(settings))


def with_watchlist_counterparts(tickers: tuple[str, ...], settings: ProviderSettings) -> tuple[str, ...]:
    """Include both listings whenever a configured watchlist ticker is selected."""
    equivalents = {}
    for etf in configured_watchlist(settings):
        us_symbol = etf.get("us_equivalent")
        if us_symbol:
            ca_symbol = etf["yahoo_symbol"].strip().upper()
            us_symbol = us_symbol.strip().upper()
            equivalents[ca_symbol] = us_symbol
            equivalents[us_symbol] = ca_symbol
    return tuple(
        symbol
        for ticker in tickers
        for symbol in (ticker, equivalents.get(ticker.strip().upper()))
        if symbol is not None
    )


def daily_price_request(
    tickers: tuple[str, ...], *, start: date | None = None, end: date | None = None
) -> HistoricalPriceRequest:
    if (start is None) != (end is None):
        raise ValueError("Supply both start and end dates together.")
    if end is None:
        end = datetime.now(UTC).date()
        start = end - timedelta(days=28)
    return HistoricalPriceRequest(tickers, start=start, end=end, interval="1d")


def ingest_daily_prices(
    request: HistoricalPriceRequest, storage: DuckDBStorage, settings: ProviderSettings
) -> dict[str, int]:
    """Fetch Yahoo Finance prices and persist them in a single transaction."""
    fetch_started_at = datetime.now(UTC)
    listings = list(YFinanceProvider(settings).fetch_with_listings(request))
    fetched_at = datetime.now(UTC)
    with _write_lock:
        logger.info("Writing daily prices to DuckDB")
        counts = upsert_yahoo_daily_prices(
            storage, listings, fetched_at=fetched_at, fetch_started_at=fetch_started_at,
        )
    return {ticker: counts.get(ticker, 0) for ticker in request.tickers}


def ingest_sector_prices(
    *,
    storage: DuckDBStorage | None = None,
    start: date | None = None,
    end: date | None = None,
) -> dict[str, int]:
    """Upsert daily bars for the configured watchlist and return counts by ticker.

    The default window is the 28 calendar days before today's UTC date.
    Explicit dates are start-inclusive and end-exclusive. Fetch and write errors
    propagate to the caller.
    """
    settings = load_provider_settings("yahoo_finance")
    watchlist = tuple(listing["yahoo_symbol"] for listing in configured_watchlist(settings))
    tickers = with_watchlist_counterparts(watchlist, settings)
    request = daily_price_request(tickers, start=start, end=end)
    return ingest_daily_prices(request, storage if storage is not None else DuckDBStorage(), settings)
