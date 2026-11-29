"""Allocate signals and simulate long-only portfolios on stored daily bars."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from ..models import DailyPrice
from .signals import Allocation, Signal, Strategy

ZERO = Decimal(0)
ONE = Decimal(1)


def target_weights(
    signal: Signal, allocation: Allocation, universe: tuple[str, ...]
) -> tuple[dict[str, Decimal], Decimal]:
    selected = signal.selected
    if not selected:
        return {}, ONE

    match allocation.method:
        case "inverse_volatility":
            inverse = {
                ticker: ONE / signal.indicators[ticker][allocation.indicator]
                for ticker in selected
            }
            total = sum(inverse.values())
            weights = {
                ticker: min(value / total, allocation.max_weight)
                for ticker, value in inverse.items()
            }
        case method:
            size = {
                "equal_weight": len(selected),
                "equal_weight_universe": len(universe),
                "equal_weight_slots": allocation.slots,
            }[method]
            weights = {ticker: ONE / size for ticker in selected}
    return weights, max(ZERO, ONE - sum(weights.values()))


@dataclass
class Trade:
    trade_date: date
    signal_date: date
    ticker: str
    notional: Decimal  # Positive is a buy, negative is a sell.
    cost: Decimal


@dataclass
class Valuation:
    trade_date: date
    equity: Decimal
    cash: Decimal


@dataclass
class BacktestResult:
    valuations: list[Valuation]
    trades: list[Trade]
    total_return: Decimal


def _period(day: date, frequency: str):
    if frequency == "weekly":
        return day.isocalendar()[:2]
    if frequency == "monthly":
        return day.year, day.month
    return day


def _execute(
    day: date,
    signal_date: date,
    weights: dict[str, Decimal],
    opens: dict[str, Decimal],
    positions: dict[str, Decimal],
    cash: Decimal,
    cost_rate: Decimal,
) -> tuple[dict[str, Decimal], Decimal, list[Trade]]:
    current = {ticker: units * opens[ticker] for ticker, units in positions.items()}
    equity = cash + sum(current.values())
    tickers = sorted(current.keys() | weights.keys())

    def orders(capital: Decimal) -> dict[str, Decimal]:
        return {
            ticker: capital * weights.get(ticker, ZERO) - current.get(ticker, ZERO)
            for ticker in tickers
        }

    # Find the post-cost capital whose target holdings can be funded at the open.
    capital = equity
    if cost_rate:
        low, high = ZERO, equity
        for _ in range(64):
            mid = (low + high) / 2
            fees = sum(abs(amount) * cost_rate for amount in orders(mid).values())
            if mid + fees <= equity:
                low = mid
            else:
                high = mid
        capital = low

    trades = [
        Trade(day, signal_date, ticker, amount, abs(amount) * cost_rate)
        for ticker, amount in orders(capital).items() if amount
    ]
    remaining = cash - sum(trade.notional + trade.cost for trade in trades)
    # Decimal division of equal weights can leave a sub-precision rounding residue.
    positions = {ticker: capital * weight / opens[ticker] for ticker, weight in weights.items()}
    return positions, max(ZERO, remaining), trades


def run_backtest(
    strategy: Strategy,
    signals: list[Signal],
    prices: list[DailyPrice],
    universe: tuple[str, ...],
    start: date,
    end: date,
    *,
    initial_capital: Decimal = Decimal(100_000),
    cost_bps: Decimal = ZERO,
) -> BacktestResult:
    if end <= start:
        raise ValueError("End must be after start.")
    if not initial_capital.is_finite() or initial_capital <= 0:
        raise ValueError("Initial capital must be finite and positive.")
    if not cost_bps.is_finite() or not 0 <= cost_bps < 10_000:
        raise ValueError("Cost must be between 0 and 10,000 basis points (exclusive upper bound).")

    bars_by_date = {}
    currencies = set()
    for bar in prices:
        if bar.ticker in universe and start <= bar.trade_date < end:
            bars_by_date.setdefault(bar.trade_date, {})[bar.ticker] = bar
            currencies.add(bar.quote_currency)
    if len(currencies) > 1:
        raise ValueError("Backtests require a single quote currency.")

    cost_rate = cost_bps / 10_000
    cash = initial_capital
    positions = {}
    marks = {}
    pending = None
    traded_weights = {}
    valuations = []
    trades = []
    in_range = [signal for signal in signals if start <= signal.as_of < end]

    if not in_range:
        raise ValueError("No stored bars in the backtest date range.")

    for index, signal in enumerate(in_range):
        day = signal.as_of
        bars = bars_by_date.get(day, {})
        opens = {}
        for ticker, bar in bars.items():
            adjusted = bar.adjusted_close
            if adjusted is None or adjusted <= 0:
                continue
            if bar.open_price is not None and bar.open_price > 0 and bar.close_price > 0:
                # Put the execution price on the same adjusted scale as the close.
                opens[ticker] = bar.open_price * adjusted / bar.close_price
            marks[ticker] = adjusted

        if pending:
            signal_date, weights = pending
            if (positions.keys() | weights.keys()) <= opens.keys():
                positions, cash, fills = _execute(
                    day, signal_date, weights, opens, positions, cash, cost_rate
                )
                trades.extend(fills)
                traded_weights = weights
                pending = None

        equity = cash + sum(units * marks[ticker] for ticker, units in positions.items())
        valuations.append(Valuation(day, equity, cash))
        if index + 1 < len(in_range):
            next_day = in_range[index + 1].as_of
            if _period(day, strategy.rebalance) != _period(next_day, strategy.rebalance):
                weights, _ = target_weights(signal, strategy.allocation, universe)
                if strategy.crossover and weights == traded_weights:
                    pending = None
                elif pending is None or pending[1] != weights:
                    pending = day, weights

    total_return = valuations[-1].equity / initial_capital - ONE
    return BacktestResult(valuations, trades, total_return)
