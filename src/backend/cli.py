"""Command-line price ingestion, strategy signals, and backtests."""

import argparse
import json
import logging
import sys
from dataclasses import asdict
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

import duckdb
from yfinance.exceptions import YFException

from .db.daily_prices import load_daily_prices
from .db.duckdb import DEFAULT_DATABASE_PATH, DuckDBStorage
from .engine.indicators import calculate_indicators
from .engine.portfolio import run_backtest, target_weights
from .engine.signals import DEFAULT_STRATEGIES, evaluate_signals, load_strategy
from .ingest import (
    configured_sector_tickers,
    daily_price_request,
    with_watchlist_counterparts,
    ingest_daily_prices,
    ingest_sector_prices,
)
from .providers.data_provider import load_provider_settings
from .providers.historical_prices import HistoricalPriceRequest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Ingest daily prices and evaluate investment strategies.")
    parser.add_argument("--db", type=Path, default=DEFAULT_DATABASE_PATH, help="DuckDB file path")
    commands = parser.add_subparsers(dest="command", required=True)
    fetch = commands.add_parser("fetch", help="Fetch daily prices for sector ETFs or explicit tickers")
    selection = fetch.add_mutually_exclusive_group()
    selection.add_argument(
        "--all-sectors", action="store_true", help="Fetch the full watchlist and its U.S. listings"
    )
    selection.add_argument(
        "tickers", nargs="*", help="Yahoo Finance symbols (default: first three configured sector ETFs)"
    )
    fetch.add_argument("--start", type=date.fromisoformat, help="Inclusive start date (YYYY-MM-DD)")
    fetch.add_argument("--end", type=date.fromisoformat, help="Exclusive end date (YYYY-MM-DD)")
    commands.add_parser("demo", help="Fetch two years of QQQ daily prices")
    for name in ("signals", "backtest"):
        command = commands.add_parser(name, help=f"Run {name} against stored daily prices")
        command.add_argument("--strategy", required=True, help="Strategy name or ID")
        command.add_argument("--strategies", type=Path, default=DEFAULT_STRATEGIES)
        universe = command.add_mutually_exclusive_group()
        universe.add_argument("--all-sectors", action="store_true")
        universe.add_argument("tickers", nargs="*")
        command.add_argument("--end", type=date.fromisoformat, default=date.max, help="Exclusive end")
        if name == "backtest":
            command.add_argument("--start", type=date.fromisoformat, required=True, help="Inclusive start")
            command.add_argument("--initial-capital", type=_decimal_arg, default=Decimal(100_000))
            command.add_argument("--cost-bps", type=_decimal_arg, default=Decimal(0))
    args = parser.parse_args(argv)

    if args.command == "fetch" and (args.start is None) != (args.end is None):
        fetch.error("--start and --end must be supplied together")

    try:
        storage = DuckDBStorage(args.db)
        if args.command in ("signals", "backtest"):
            run_strategy_command(args, storage)
            return 0
        if args.command == "fetch" and args.all_sectors:
            counts = ingest_sector_prices(storage=storage, start=args.start, end=args.end)
        else:
            settings = load_provider_settings("yahoo_finance")
            if args.command == "demo":
                request = HistoricalPriceRequest(("QQQ",), period="2y", interval="1d")
            else:
                tickers = tuple(args.tickers) or configured_sector_tickers(settings)[:3]
                request = daily_price_request(
                    with_watchlist_counterparts(tickers, settings), start=args.start, end=args.end,
                )
            counts = ingest_daily_prices(request, storage, settings)
    except (YFException, duckdb.Error, OSError, ValueError, KeyError, InvalidOperation) as error:
        action = "Fetch" if args.command in ("fetch", "demo") else args.command.capitalize()
        print(f"{action} failed: {error}", file=sys.stderr)
        return 1

    for symbol, count in counts.items():
        print(f"{symbol}: {count} daily bars")
    print(f"DuckDB: {args.db.resolve()}")
    return 0


def _decimal_arg(value: str) -> Decimal:
    try:
        return Decimal(value)
    except InvalidOperation as error:
        raise argparse.ArgumentTypeError("Expected a decimal number.") from error


def run_strategy_command(args: argparse.Namespace, storage: DuckDBStorage) -> None:
    strategy = load_strategy(args.strategy, args.strategies)
    if args.tickers:
        tickers = tuple(args.tickers)
    else:
        sectors = configured_sector_tickers(load_provider_settings("yahoo_finance"))
        tickers = sectors if args.all_sectors else sectors[:3]

    # Read stored pre-period history as well, so crossover state can be replayed.
    universe = HistoricalPriceRequest(tickers, start=date.min, end=args.end).tickers
    prices = load_daily_prices(storage, universe, date.min, args.end, "yahoo_finance")
    signals = list(evaluate_signals(strategy, calculate_indicators(prices, strategy.indicators), universe))
    if not signals:
        raise ValueError("No stored bars for this universe before the end date.")
    if args.command == "signals":
        signal = signals[-1]
        weights, cash = target_weights(signal, strategy.allocation, universe)
        output = {**asdict(signal), "target_weights": weights, "cash_weight": cash}
    else:
        output = asdict(run_backtest(
            strategy, signals, prices, universe, args.start, args.end,
            initial_capital=args.initial_capital, cost_bps=args.cost_bps,
        ))
    print(json.dumps({"strategy_id": strategy.id, **output}, default=str))


if __name__ == "__main__":
    logging.basicConfig(format="%(module)-13s  %(message)s")
    logging.getLogger("backend").setLevel(logging.INFO)
    raise SystemExit(main())
