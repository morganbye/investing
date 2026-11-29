"""Compute reusable trailing indicators from each ticker's adjusted closes."""

from collections import defaultdict
from collections.abc import Iterable, Sequence
from datetime import date
from decimal import Decimal
from statistics import stdev
from typing import Literal

from pydantic import BaseModel, PositiveInt

from ..models import DailyPrice

Series = dict[str, dict[date, dict[str, Decimal]]]


class Indicator(BaseModel, extra="forbid", frozen=True):
    type: Literal["sma", "return", "rsi", "annualized_volatility"]
    window: PositiveInt


def simple_moving_average(values: Sequence[Decimal]) -> Decimal:
    return sum(values, Decimal(0)) / len(values)


def trailing_return(values: Sequence[Decimal]) -> Decimal:
    return values[-1] / values[0] - 1


def relative_strength_index(values: Sequence[Decimal]) -> Decimal:
    changes = [current - previous for previous, current in zip(values, values[1:])]
    gains = sum(max(change, 0) for change in changes)
    losses = sum(max(-change, 0) for change in changes)
    return Decimal(100) * gains / (gains + losses) if gains or losses else Decimal(50)


def annualized_volatility(values: Sequence[Decimal]) -> Decimal:
    returns = [current / previous - 1 for previous, current in zip(values, values[1:])]
    return stdev(returns) * Decimal(252).sqrt() if len(returns) > 1 else Decimal(0)


INDICATORS = {
    "sma": simple_moving_average,
    "return": trailing_return,
    "rsi": relative_strength_index,
    "annualized_volatility": annualized_volatility,
}


def calculate_indicators(prices: Iterable[DailyPrice], definitions: dict[str, Indicator]) -> Series:
    by_ticker = defaultdict(list)
    for bar in sorted(prices, key=lambda bar: (bar.ticker, bar.trade_date)):
        by_ticker[bar.ticker].append(bar)

    result = {}
    for ticker, bars in by_ticker.items():
        observations = {}
        closes = []
        for bar in bars:
            values = observations[bar.trade_date] = {}
            close = bar.adjusted_close
            if close is None or close <= 0:
                closes.clear()
                continue
            closes.append(close)
            values["adjusted_close"] = close
            calculated = {}
            for name, definition in definitions.items():
                size = definition.window + int(definition.type != "sma")
                if len(closes) >= size:
                    if definition not in calculated:
                        calculated[definition] = INDICATORS[definition.type](closes[-size:])
                    values[name] = calculated[definition]
        result[ticker] = observations
    return result
