"""Read daily prices and persist Yahoo Finance price snapshots."""

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from ..models import DailyPrice
from ..providers.historical_prices import PriceBar
from ..providers.yahoo_finance import YahooListing
from .duckdb import DuckDBStorage

_EXCHANGE_MICS = {
    "NMS": "XNAS",
    "NGM": "XNAS",
    "NCM": "XNAS",
    "NYQ": "XNYS",
    "ASE": "XASE",
    "PCX": "ARCX",
    "BTS": "BATS",
    "TOR": "XTSE",
    "VAN": "XTSX",
    "CNQ": "XCNQ",
    "LSE": "XLON",
    "HKG": "XHKG",
    "ASX": "XASX",
}

_UPSERT_PRICE = """
    INSERT INTO daily_prices (
        instrument_id, provider_id, trade_date, fetch_date, quote_currency,
        open_price, high_price, low_price, close_price, adjusted_close, volume,
        dividend_per_share, capital_gain_per_share, split_ratio, fetched_at
    )
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ON CONFLICT (instrument_id, provider_id, trade_date, fetch_date) DO UPDATE SET
        quote_currency = excluded.quote_currency,
        open_price = excluded.open_price,
        high_price = excluded.high_price,
        low_price = excluded.low_price,
        close_price = excluded.close_price,
        adjusted_close = excluded.adjusted_close,
        volume = excluded.volume,
        dividend_per_share = excluded.dividend_per_share,
        capital_gain_per_share = excluded.capital_gain_per_share,
        split_ratio = excluded.split_ratio,
        fetched_at = excluded.fetched_at
    WHERE excluded.fetched_at >= daily_prices.fetched_at
"""


def load_daily_prices(
    storage: DuckDBStorage,
    tickers: tuple[str, ...],
    start: date,
    end: date,
    provider: str,
    *,
    lookback: int = 0,
) -> list[DailyPrice]:
    """Read latest bars in [start, end), plus up to lookback earlier bars per ticker."""
    sql = """
        SELECT s.symbol AS ticker, p.trade_date, p.quote_currency,
               p.open_price, p.high_price, p.low_price, p.close_price,
               p.adjusted_close, p.volume, p.dividend_per_share,
               p.capital_gain_per_share, p.split_ratio, p.fetch_date
        FROM latest_daily_prices p
        JOIN provider_symbols s USING (instrument_id, provider_id)
        JOIN data_providers d USING (provider_id)
        WHERE d.code = ?
          AND s.symbol IN (SELECT unnest(?))
          AND p.trade_date < ?
    """
    params = [provider, list(tickers), end]
    if lookback:
        sql += """
            QUALIFY p.trade_date >= ? OR row_number() OVER (
                PARTITION BY s.symbol, p.trade_date < ?
                ORDER BY p.trade_date DESC
            ) <= ?
        """
        # Each ticker has at most one observation per date.
        params.extend([start, start, min(lookback, start.toordinal() - 1)])
    else:
        sql += " AND p.trade_date >= ?"
        params.append(start)

    rows = storage.load(sql + " ORDER BY s.symbol, p.trade_date", params)
    return [DailyPrice.model_validate(row) for row in rows]


def upsert_yahoo_daily_prices(
    storage: DuckDBStorage,
    listings: list[tuple[str, list[PriceBar], YahooListing]],
    *,
    fetched_at: datetime,
    fetch_started_at: datetime | None = None,
) -> dict[str, int]:
    """Save completed trading dates in one transaction, returning counts by ticker."""
    fetch_date = fetched_at.astimezone(UTC).date()
    with storage.transaction() as connection:
        provider_id = connection.execute(
            "SELECT provider_id FROM data_providers WHERE code = 'yahoo_finance'"
        ).fetchone()[0]
        counts = {}
        for symbol, bars, listing in listings:
            timezone = ZoneInfo(listing.timezone)
            today = fetched_at.astimezone(timezone).date()
            regular_close = listing.regular_close
            include_today = (
                fetch_started_at is not None
                and regular_close is not None
                and regular_close.astimezone(timezone).date() == today
                and regular_close <= fetch_started_at
            )
            bars_by_date = {
                trade_date: bar
                for bar in bars
                if (trade_date := bar.timestamp.astimezone(timezone).date()) < today
                or (include_today and trade_date == today)
            }
            counts[symbol] = len(bars_by_date)
            if not bars_by_date:
                continue
            instrument = connection.execute(
                "SELECT instrument_id FROM provider_symbols WHERE provider_id = ? AND symbol = ?",
                [provider_id, symbol],
            ).fetchone()
            if instrument is None:
                mic = _EXCHANGE_MICS.get(listing.exchange)
                if mic is None:
                    raise ValueError(
                        f"Yahoo exchange {listing.exchange!r} for {symbol} needs an "
                        "exchange MIC mapping or an existing provider_symbols entry."
                    )
                ticker = symbol
                if listing.exchange in ("TOR", "VAN", "CNQ", "LSE", "HKG", "ASX"):
                    ticker = symbol.rsplit(".", 1)[0]
                connection.execute("""
                    INSERT INTO instruments (
                        ticker, exchange_mic, exchange_timezone, instrument_type, trading_currency
                    ) VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT (exchange_mic, ticker) DO NOTHING
                """, [ticker, mic, listing.timezone, listing.instrument_type, listing.currency])
                instrument = connection.execute(
                    "SELECT instrument_id FROM instruments WHERE exchange_mic = ? AND ticker = ?",
                    [mic, ticker],
                ).fetchone()
                connection.execute(
                    "INSERT INTO provider_symbols (instrument_id, provider_id, symbol) VALUES (?, ?, ?)",
                    [instrument[0], provider_id, symbol],
                )

            connection.executemany(_UPSERT_PRICE, [
                (
                    instrument[0], provider_id, trade_date, fetch_date, listing.currency,
                    bar.open, bar.high, bar.low, bar.close, bar.adjusted_close, bar.volume,
                    bar.dividend_per_share, bar.capital_gain_per_share, bar.split_ratio, fetched_at,
                )
                for trade_date, bar in sorted(bars_by_date.items())
            ])
        return counts
