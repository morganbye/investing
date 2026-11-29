from datetime import date
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException, Query
from frontend.routes import router as frontend_router

from .db import DuckDBStorage
from .db.daily_prices import load_daily_prices
from .ingest import configured_sector_etfs, ingest_sector_prices
from .models import DailyPrice, TransformPoint
from .providers.data_provider import load_provider_settings
from .providers.historical_prices import HistoricalPriceRequest
from .transformers import MovingAverage

app = FastAPI(title="Investing API")
storage = DuckDBStorage()
app.include_router(frontend_router)


@app.get("/tickers")
def tickers(include_us: bool = False) -> list[dict[str, str | date | None]]:
    """List configured Yahoo Finance tickers and their stored trading dates."""
    settings = load_provider_settings("yahoo_finance")
    sectors = configured_sector_etfs(settings)
    listings = [
        (etf["yahoo_symbol"], etf.get("sector"), etf.get("us_equivalent"))
        for etf in sectors
    ]
    if include_us:
        listings.extend(
            (etf["us_equivalent"], etf.get("sector"), None)
            for etf in sectors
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


def _validated_tickers(tickers: list[str], start: date, end: date) -> tuple[str, ...]:
    try:
        return HistoricalPriceRequest(tuple(tickers), start=start, end=end).tickers
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@app.post("/daily-prices/refresh")
def refresh_daily_prices() -> dict[str, int]:
    """Refresh daily bars for all configured sector ETFs and return counts by ticker."""
    return ingest_sector_prices(storage=storage)
