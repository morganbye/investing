"""Simple moving-average crossover rules."""

from dataclasses import dataclass
from datetime import date

from .base import AlertRule, TickerHistory, Watch


@dataclass(frozen=True)
class CrossoverRule(AlertRule):
    crossing_days: int
    reference_days: int

    def scan(self, history: TickerHistory, since: date, watch: Watch) -> None:
        crossing = history.sma(self.crossing_days)
        reference = history.sma(self.reference_days)
        if 50 in (self.crossing_days, self.reference_days):
            watch.sma50 = history.sma(50).get(history.bars[-1].trade_date)
        for previous, current in zip(history.bars, history.bars[1:]):
            before, today = previous.trade_date, current.trade_date
            watch.ready = before in crossing and before in reference
            if (
                watch.ready and today >= since
                and crossing[before] <= reference[before]
                and crossing[today] > reference[today]
            ):
                watch.alerts.append(today)
