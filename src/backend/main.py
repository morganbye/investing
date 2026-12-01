import logging
from datetime import date, datetime, timedelta
from threading import Lock
from time import monotonic
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from fastapi import FastAPI, HTTPException, Query
from frontend.routes import router as frontend_router

from .alerts import Watch, alert_processor
from .alerts.heartbeat import HEARTBEAT_LOOKBACK, Heartbeat, heartbeats
from .db import DuckDBStorage
from .db.daily_prices import load_daily_prices
from .ingest import configured_watchlist, ingest_sector_prices, with_watchlist_counterparts
from .models import DailyPrice, TransformPoint
from .providers.data_provider import load_provider_settings
from .providers.historical_prices import HistoricalPriceRequest
from .recommendations import (
    RecommendationSettings, RuleSettings,
    load_rules, save_rules, validate_rule_scopes,
)
from .transformers import MovingAverage

logger = logging.getLogger(__name__)
_refresh_lock = Lock()
_refresh_result: tuple[float, dict[str, int]] | None = None
_REFRESH_REUSE_SECONDS = 300

app = FastAPI(title="Investing API")
storage = DuckDBStorage()
app.include_router(frontend_router)


@app.get("/tickers")
def tickers(include_us: bool = False) -> list[dict[str, str | date | None]]:
    """List configured Yahoo Finance tickers and their stored trading dates."""
    settings = load_provider_settings("yahoo_finance")
    watchlist = configured_watchlist(settings)
    listings = [
        (etf["yahoo_symbol"], etf.get("sector"), etf.get("us_equivalent"))
        for etf in watchlist
    ]
    if include_us:
        listings.extend(
            (etf["us_equivalent"], etf.get("sector"), None)
            for etf in watchlist
            if "us_equivalent" in etf
        )
    symbols = [symbol for symbol, _, _ in listings]
    rows = storage.load("""
        SELECT s.symbol, min(p.trade_date) AS first_date, max(p.trade_date) AS last_date
        FROM daily_prices p
        JOIN provider_symbols s USING (instrument_id, provider_id)
        JOIN data_providers d USING (provider_id)
        WHERE d.code = ? AND s.symbol IN (SELECT unnest(?))
        GROUP BY s.symbol
    """, ["yahoo_finance", symbols])
    coverage = {row["symbol"]: row for row in rows}
    return [
        {
            "symbol": symbol,
            "sector": sector,
            "us_equivalent": us_equivalent,
            "first_date": coverage.get(symbol, {}).get("first_date"),
            "last_date": coverage.get(symbol, {}).get("last_date"),
        }
        for symbol, sector, us_equivalent in listings
    ]


@app.get("/health")
def health() -> dict[str, str]:
    storage.load("SELECT 1")
    return {"status": "ok"}


@app.get("/daily-prices")
def daily_prices(
    tickers: Annotated[list[str], Query(min_length=1, description="Repeat for each ticker")],
    start: Annotated[date, Query(description="Inclusive trading date")],
    end: Annotated[date, Query(description="Exclusive trading date")],
    provider: Annotated[str, Query(min_length=1)] = "yahoo_finance",
) -> list[DailyPrice]:
    """Return the latest stored daily bars for the selected provider."""
    symbols = _validated_tickers(tickers, start, end)
    return load_daily_prices(storage, symbols, start, end, provider)


@app.get("/daily-prices/transform")
def transform_daily_prices(
    tickers: Annotated[list[str], Query(min_length=1, description="Repeat for each ticker")],
    start: Annotated[date, Query(description="Inclusive output date")],
    end: Annotated[date, Query(description="Exclusive output date")],
    transform: Annotated[Literal["moving_average"], Query()],
    days: Annotated[int, Query(gt=0, description="Number of trading observations")],
    provider: Annotated[str, Query(min_length=1)] = "yahoo_finance",
) -> list[TransformPoint]:
    """Compute a transform from the latest stored daily bars."""
    match transform:
        case "moving_average":
            transformer = MovingAverage(days)
        case _:
            raise HTTPException(status_code=422, detail="Unknown transform.")

    symbols = _validated_tickers(tickers, start, end)
    prices = load_daily_prices(storage, symbols, start, end, provider, lookback=transformer.lookback)
    return [point for point in transformer.transform(prices) if point.trade_date >= start]


@app.get("/daily-prices/heartbeat")
def daily_heartbeats(ticker: str, start: date, end: date) -> list[Heartbeat]:
    """Return the heartbeat levels and exits for a ticker in the chart range."""
    symbols = _validated_tickers([ticker], start, end)
    bars = load_daily_prices(
        storage, symbols, start, end, "yahoo_finance", lookback=HEARTBEAT_LOOKBACK,
    )
    return [level for level in heartbeats(bars) if level.trade_date >= start]


def _validated_tickers(tickers: list[str], start: date, end: date) -> tuple[str, ...]:
    try:
        return HistoricalPriceRequest(tuple(tickers), start=start, end=end).tickers
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@app.post("/daily-prices/refresh")
def refresh_daily_prices(reuse_recent: bool = False) -> dict[str, int]:
    """Refresh the watchlist or reuse a successful refresh during app startup."""
    global _refresh_result
    with _refresh_lock:
        if reuse_recent and _refresh_result:
            completed_at, counts = _refresh_result
            if monotonic() - completed_at < _REFRESH_REUSE_SECONDS:
                return counts
        if reuse_recent:
            today = datetime.now(ZoneInfo("America/Toronto")).date()
            counts = ingest_sector_prices(
                storage=storage, start=today - timedelta(days=28), end=today + timedelta(days=1),
            )
        else:
            return ingest_sector_prices(storage=storage)
        _refresh_result = (monotonic(), counts) if counts and all(counts.values()) else None
        if _refresh_result is None:
            raise HTTPException(status_code=502, detail="Some watchlist prices could not be refreshed.")
        return counts


def _recommendation_symbols() -> tuple[str, ...]:
    settings = load_provider_settings("yahoo_finance")
    canadian = tuple(etf["yahoo_symbol"] for etf in configured_watchlist(settings))
    return tuple(dict.fromkeys(
        symbol.strip().upper() for symbol in with_watchlist_counterparts(canadian, settings)
    ))


def _recommendation_configuration() -> tuple[tuple[str, ...], dict[str, RuleSettings]]:
    symbols = _recommendation_symbols()
    try:
        return symbols, load_rules(symbols)
    except (OSError, ValueError) as error:
        logger.error("Invalid recommendations.toml: %s", error)
        raise HTTPException(status_code=500, detail="Invalid recommendations.toml.") from error


@app.get("/recommendations/rules")
def recommendation_rules() -> dict[str, RuleSettings]:
    """List configured alert rules and their scopes."""
    return _recommendation_configuration()[1]


@app.put("/recommendations/rules")
def update_recommendation_rules(config: RecommendationSettings) -> dict[str, RuleSettings]:
    """Validate and save alert settings for future checks."""
    symbols = _recommendation_symbols()
    try:
        validate_rule_scopes(config.rules, symbols)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    try:
        save_rules(config.rules)
    except OSError as error:
        logger.error("Could not write recommendations.toml: %s", error)
        raise HTTPException(status_code=500, detail="Could not write recommendations.toml.") from error
    return config.rules


@app.get("/recommendations")
def recommendations(days: Annotated[int, Query(ge=1, le=90)] = 28) -> list[Watch]:
    """Return watchlist readings and alerts for a trailing calendar-day window."""
    today = datetime.now(ZoneInfo("America/Toronto")).date()
    since = today - timedelta(days=days - 1)
    symbols, rules = _recommendation_configuration()
    scopes = {
        rule: symbols if settings.tickers == "all" else settings.tickers
        for rule, settings in rules.items() if settings.enabled
    }
    if not scopes:
        return []
    tickers = tuple(dict.fromkeys(ticker for scope in scopes.values() for ticker in scope))
    bars = load_daily_prices(
        storage, tickers, since, today + timedelta(days=1), "yahoo_finance",
        lookback=201,
    )
    return alert_processor.evaluate(bars, since, scopes)
