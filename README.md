# Investing

From the repository root, use [uv](https://docs.astral.sh/uv/getting-started/installation/) to install dependencies and run the backend.

```sh
uv sync --locked
uv run uvicorn backend.main:app --app-dir src --reload --reload-dir src
```

Open [the API docs](http://127.0.0.1:8000/docs) or request `GET /health` to check DuckDB connectivity. The first health request creates `data/investing.duckdb` in the Git-ignored `data/` directory.

Open the [weekly overview](http://127.0.0.1:8000/) for Canadian sector ETF
returns and U.S. ETF dollar volume over the seven calendar days ending at
the latest stored watchlist session. Gold, silver, and Bitcoin prices use
unhedged Canadian-dollar listings (CGL-C.TO, SVR-C.TO, and BTCC-B.TO).
Their U.S. dollar volume comes from GLD, SLV, and IBIT, respectively. Volume tiles
show the week-over-week change in average dollar volume per U.S. trading
session and the estimated weekly USD total. Each session's dollar volume
is shares traded multiplied by its closing price. Each tile opens its ticker in Market Explorer.

Open [Alerts](http://127.0.0.1:8000/alerts) for the signal watchlist and recent alerts. Opening an app tab refreshes Yahoo
Finance daily bars before evaluating alerts. Navigation reuses a successful
refresh for up to five minutes. Today's bar is included when Yahoo Finance reports
that the regular session had closed before the fetch began.

In Alerts, use **Alert rules** to enable or pause each rule
and choose the whole watchlist or specific symbols. **Save rules** writes these
settings to `recommendations.toml` and reruns the alert check using saved closes.
The whole watchlist includes the Canadian listings and their U.S. equivalents.
The alert feed defaults to the last 28 calendar days, with a 90-day option.
The newest signals appear first.

Heartbeat exits are enabled for the whole watchlist. The rule looks for at
least six alternating visits to the outer fifths of a 30-session closing range.
The range must span at least 3% of support. An exit is a close below support
or above resistance after the previous close stayed within its prior range.
The rule needs 31 prior closes to make that comparison.

Open [Market Explorer](http://127.0.0.1:8000/chart) to chart daily closes for the
Yahoo Finance watchlist in `providers.toml`. The ticker picker shows
configured symbols, including those awaiting a data load. Date presets end
at the latest stored trading date for the selected ticker. Toggle 20-, 50-,
and 200-session simple moving averages and a separate volume pane.
Hover over the chart or focus it and use the arrow keys to inspect a session.
Enable **Heartbeat levels** to show dashed support and resistance lines and
markers at exit closes. Opening a heartbeat alert selects its session and
enables the overlay.
Click a session to anchor **Zoom in**, or focus the chart and press **+** or
**−**. Use **Pan dates** to move the zoomed window and **Reset zoom** to
restore the selected date preset.

The page, assets, and routes that serve them live in `src/frontend/`. The
backend includes those routes and exposes configured symbols, their U.S. equivalents, and stored date coverage through
`GET /tickers`. Use `include_us=true` to also list the U.S. ETFs.

## Data providers

Implement `DataProvider[RequestT, ResultT]` from `backend.providers.data_provider` and
override `fetch(request)`. Use shared request and result types for adapters
that callers should be able to use interchangeably. Instantiate an adapter with
`load_provider_settings("your_provider")`.

Add a table in `providers.toml` for each adapter. Put provider-specific settings
under its `options` table. For authenticated providers, set `token_env` to the
name of the environment variable that supplies the token. The loader resolves
credentials for the requested provider when the adapter is configured.

For local development, copy `.env.example` to `.env` and fill in the required
tokens. Run the backend with uv's environment file option.

```sh
uv run --env-file .env uvicorn backend.main:app --app-dir src --reload --reload-dir src
```

For other launchers, set the same variables in the process environment.

### Fetch historical prices from Yahoo Finance

The yfinance history interface requires no API key. Its default period, interval,
and timeout are configured under `[providers.yahoo_finance.options]` in
`providers.toml`.

```sh
PYTHONPATH=src uv run --locked python - <<'PY'
from datetime import date

from backend.providers.data_provider import load_provider_settings
from backend.providers.historical_prices import HistoricalPriceRequest
from backend.providers.yahoo_finance import YFinanceProvider

provider = YFinanceProvider(load_provider_settings("yahoo_finance"))
prices = provider.fetch(HistoricalPriceRequest(
    tickers=("AAPL", "VFV.TO"),
    start=date(2026, 1, 5),
    end=date(2026, 1, 10),
    interval="1d",
))
print(prices["AAPL"][-1])
PY
```

The start date is inclusive and the end date is exclusive. For a relative
lookback, supply `period="6mo"` in place of the date bounds. With neither a
period nor date bounds, the provider uses its configured default period.
Results are keyed by ticker and contain timestamped OHLCV bars with adjusted
close as a separate field. Timestamps retain each listing's exchange timezone.

## Daily market data

Run the CLI from the repository root.

```sh
PYTHONPATH=src uv run --locked python -m backend.cli fetch
PYTHONPATH=src uv run --locked python -m backend.cli fetch --all-sectors
PYTHONPATH=src uv run --locked python -m backend.cli fetch AAPL VFV.TO --start 2026-01-05 --end 2026-01-10
PYTHONPATH=src uv run --locked python -m backend.cli fetch AAPL VFV.TO
PYTHONPATH=src uv run --locked python -m backend.cli demo
```

With no tickers, `fetch` uses the first three entries in the ordered
`sector_etfs` list in `providers.toml`: `ZXLK.TO`, `ZXLF.TO`, and `ZXLE.TO`.
Use `--all-sectors` to fetch all 11 configured sector pairs followed by the
gold, silver, and Bitcoin pairs.
The `us_equivalent` field in `providers.toml` pairs each Canadian listing
with its U.S. counterpart. Fetching either member loads both. Other explicit
symbols are fetched as listed. Combining
`--all-sectors` with explicit symbols is a usage error.

Run the CLI tests with `PYTHONPATH=src uv run --locked python -m unittest discover -s tests`.

The date range includes the start and excludes the end. Omit both dates for
the previous four weeks. The demo fetches two years of QQQ daily bars.
Each command skips the current exchange-local trading date. The CLI registers
new symbols on recognized exchanges and reuses existing provider symbol
mappings. Pass `--db path/to/prices.duckdb` before the subcommand to use a
different database.

### Weekly watchlist refresh

Call `ingest_sector_prices` from a Python ETL job with `src` on its import
path. It uses the same 28-day window and configured watchlist as
`fetch --all-sectors`.

```python
from backend.ingest import ingest_sector_prices

counts = ingest_sector_prices()
```

The function returns a dictionary of daily bar counts by ticker, including
zero for tickers with no eligible bars. Fetch and storage errors propagate
to the caller. Pass `storage=DuckDBStorage(path)` for a custom database or
supply both `start` and `end` as dates for an explicit window.

With the backend running, a frontend or other HTTP client can trigger the
same refresh with a POST request. The request waits for the upsert and
returns the counts as a JSON object.

```sh
curl --fail-with-body -X POST http://127.0.0.1:8000/daily-prices/refresh
```

### DuckDB storage

`backend.db.LocalStorage` defines the local read and batch append interface.
`DuckDBStorage` defaults to `data/investing.duckdb` at the project root and
accepts a custom file path. It applies the schema in
`src/backend/db/schema.sql` on first use, including through `GET /health`.
Call `initialize()` to apply it explicitly. Existing price rows are migrated
automatically using the UTC date of their original `fetched_at` timestamp.

```sh
PYTHONPATH=src uv run python - <<'PY'
from backend.db import DuckDBStorage

storage = DuckDBStorage()
providers = storage.load(
    "SELECT provider_id, name FROM data_providers WHERE code = ?",
    ["yahoo_finance"],
)
print(providers)
PY
```

`save(table, rows)` appends a batch of dictionaries with matching column
names. Values are bound as parameters. A constraint violation rolls back
the entire batch.

- `data_providers` stores source identity. Adapter configuration and
  credentials stay in the existing TOML and environment setup.
- `instruments` identifies a listing by exchange MIC and ticker and gives it
  a stable integer ID. ETF metadata includes sector focus, hedge status, hedge
  currency, and fund base currency. A null hedge status means unknown. Sector
  focus describes the fund mandate and is nullable for broad-market ETFs.
- `provider_symbols` maps a listing to its source symbol, such as `VFV.TO`.
- `daily_prices` stores one row per listing, source, exchange-local
  trading date, and UTC fetch date. A same-day rerun updates that day's
  snapshot. A later fetch date retains a separate version. The table keeps
  OHLC, adjusted close, volume, distributions, and
  splits together. `quote_currency` records the currency of the row's
  monetary values and can differ from the fund base currency. Prices and
  cash amounts use eight decimal places. `fetched_at` records retrieval time.

Use `latest_daily_prices` to read the most recent snapshot per listing,
source, and trading date.

The API exposes the same data through `GET /daily-prices`. Repeat `tickers`
for each provider symbol. Supply an inclusive `start` and exclusive `end` in
`YYYY-MM-DD` format. The optional `provider` query parameter defaults to
`yahoo_finance`.

```sh
curl 'http://127.0.0.1:8000/daily-prices?tickers=AAPL&tickers=VFV.TO&start=2026-01-05&end=2026-01-10'
```

The endpoint returns stored bars ordered by ticker and trading date, including
their fetch dates. Decimal prices and cash amounts are JSON
strings to preserve precision. A query with no matching bars returns an empty
array.

```sql
SELECT p.trade_date, p.close_price, p.adjusted_close, p.fetch_date
FROM latest_daily_prices p
JOIN provider_symbols s USING (instrument_id, provider_id)
JOIN data_providers d USING (provider_id)
WHERE d.code = 'yahoo_finance' AND s.symbol = 'QQQ'
ORDER BY p.trade_date DESC
LIMIT 10;
```

For Yahoo Finance, use
`Ticker.history(interval="1d", auto_adjust=False, actions=True)`.
Store Yahoo's OHLC as delivered in that mode, which can already reflect split
adjustments. Keep `Adj Close` separately and refresh older adjusted values
when distributions or splits revise the series. Convert action zeros to
nulls for rows without that action. Missing action fields also map to null,
so null alone cannot establish that the source checked for an action.
Store dates in the exchange timezone and ingest completed sessions only.
Enrich ETF sector and hedge metadata from the fund issuer when available.

Bulk-load history ordered by `instrument_id, provider_id, trade_date` to help
DuckDB's zonemaps skip row groups for listing and date-range queries. Resolve
the listing ID before querying and select the price columns needed. Incremental loads can reduce clustering
over time, so measure with real queries before adding indexes or reclustering.

### On-demand price transforms

Use `GET /daily-prices/transform` with the same ticker, date, and provider
parameters. Select `transform=moving_average` and supply a positive integer
`days`, such as 50, 100, or 200.

```sh
curl 'http://127.0.0.1:8000/daily-prices/transform?tickers=QQQ&start=2026-01-05&end=2026-02-01&transform=moving_average&days=50'
```

The simple moving average uses the latest stored `close_price` for each of
the last `days` trading observations per ticker, including the output date.
The endpoint reads available history before `start` to fill the window and
omits dates with insufficient history. Each result has `ticker`,
`trade_date`, and a decimal string `value`. Results are computed on request.

Implement `Transformer[InputT, ResultT]` in `backend.transformers` to add
calculations over loaded observations.

## Strategy signals and backtests

The indicator engine computes trailing indicators per ticker. The signal
engine applies eligibility rules, ranking, and crossovers. The portfolio
engine turns selections into target weights and simulates execution. Both
commands use the same indicator and signal code and read stored Yahoo Finance
bars from DuckDB.

| ID | Strategy | Schedule |
| --- | --- | --- |
| 1 | Relative momentum | Weekly |
| 2 | Trend following | Weekly |
| 3 | Dual momentum | Monthly |
| 4 | Trend mean reversion | Weekly |
| 5 | Minimum volatility | Monthly |
| 6 | Golden cross | Daily |

Run from the repository root after loading sufficient history with
`fetch --start … --end …`. Strategy 6 needs 201 valid daily observations to
detect its first possible crossover.

```sh
PYTHONPATH=src uv run --locked python -m backend.cli signals --strategy 6 --all-sectors
PYTHONPATH=src uv run --locked python -m backend.cli backtest --strategy golden_cross --all-sectors --start 2026-01-01 --end 2026-11-01 --cost-bps 10
```

Omit the universe options to use the first three configured sector ETFs.
Alternatively, pass explicit ticker symbols immediately after the subcommand.
The optional `--end` is exclusive. Backtests begin in cash on the inclusive
`--start` date and use earlier bars to warm up indicators and recover
crossover state. Use `--strategies PATH` to load another TOML file with the
same schema as `strategies.toml`.

Strategy 6 enters when the 50-session SMA moves above the 200-session SMA
after being at or below it. It holds until a death cross and uses equal
slices of the full universe, leaving unused slices in cash. A ticker whose
first valid fast SMA is already above its slow SMA waits for an observed
golden cross. The simulator rebalances its targets when the selection changes.

The signal command previews targets as of the latest stored session in the
requested range. Backtests schedule weekly and monthly signals from the last
observed session before the next week or month. Orders fill at the following
open when all required opening prices are available. A newer target can
supersede an unfilled rebalance. The simulator uses dividend- and
split-adjusted prices, fractional positions, a single quote currency,
zero cash interest, and optional proportional costs per trade. The default
initial capital is 100,000 and transaction costs default to zero.

Both commands emit JSON. Signals include indicator values, crossover events,
and target weights. Backtests include daily equity and cash, a trade ledger,
and total return. Decimal quantities are serialized as strings.
