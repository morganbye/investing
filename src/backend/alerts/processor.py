"""Dispatch configured rules across their ticker scopes."""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import date

from ..models import DailyPrice
from .base import AlertRule, TickerHistory, Watch


class AlertProcessor:
    def __init__(self, rules: Mapping[str, AlertRule]) -> None:
        self.rules = rules

    def evaluate(
        self, prices: list[DailyPrice], since: date, scopes: Mapping[str, Sequence[str]],
    ) -> list[Watch]:
        bars_by_ticker = defaultdict(list)
        for bar in sorted(prices, key=lambda bar: bar.trade_date):
            bars_by_ticker[bar.ticker].append(bar)

        histories = {}
        watches = []
        for name, tickers in scopes.items():
            rule = self.rules[name]
            for ticker in tickers:
                if ticker not in histories:
                    histories[ticker] = TickerHistory(ticker, bars_by_ticker[ticker])
                watches.append(rule.evaluate(name, histories[ticker], since))
        return watches
