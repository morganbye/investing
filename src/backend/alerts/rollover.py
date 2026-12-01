"""Sell signals from a rising 20-session average that turns down."""

from datetime import date

from .base import AlertRule, TickerHistory, Watch


class RolloverRule(AlertRule):
    def scan(self, history: TickerHistory, since: date, watch: Watch) -> None:
        bars = history.bars
        averages = history.sma(20)
        first_index = 19 + 7  # The first 20-day SMA plus seven trading sessions.
        watch.ready = len(bars) > first_index
        for index in range(first_index, len(bars)):
            today, yesterday, peak = bars[index], bars[index - 1], bars[index - 2]
            if today.trade_date < since:
                continue
            peak_average = averages[peak.trade_date]
            if (
                peak_average > averages[bars[index - 7].trade_date]
                and peak_average > averages[bars[index - 3].trade_date]
                and peak_average > averages[yesterday.trade_date] > averages[today.trade_date]
                and yesterday.close_price < averages[yesterday.trade_date]
                and today.close_price < averages[today.trade_date]
            ):
                watch.alerts.append(today.trade_date)
