"""Find recurring trading ranges and alert on exits from those ranges."""

from collections.abc import Iterator
from datetime import date
from decimal import Decimal

from ..models import DailyPrice
from .base import AlertRule, Heartbeat, TickerHistory, Watch

_RANGE_SESSIONS = 30
HEARTBEAT_LOOKBACK = _RANGE_SESSIONS + 1


def heartbeats(bars: list[DailyPrice]) -> Iterator[Heartbeat]:
    """Evaluate each bar against a range formed entirely by earlier sessions."""
    closes = [bar.close_price for bar in bars]
    for index in range(HEARTBEAT_LOOKBACK, len(bars)):
        window = closes[index - _RANGE_SESSIONS:index]
        support, resistance = min(window), max(window)
        width = resistance - support
        if support <= 0 or width < support * Decimal("0.03"):
            continue

        # Count alternating visits to the outer fifths of the range. Interior
        # closes and repeated visits to the same side do not add a swing.
        tolerance = width / 5
        previous_side = None
        visits = 0
        for close in window:
            if close <= support + tolerance:
                side = "support"
            elif close >= resistance - tolerance:
                side = "resistance"
            else:
                continue
            if side != previous_side:
                visits += 1
                previous_side = side
        if visits < 6:
            continue

        # Require the final close in the window to have stayed inside the
        # preceding range, so consecutive new highs or lows emit one exit.
        earlier = closes[index - HEARTBEAT_LOOKBACK:index - 1]
        if not min(earlier) <= window[-1] <= max(earlier):
            continue
        close = closes[index]
        direction = None
        if close < support:
            direction = "below"
        elif close > resistance:
            direction = "above"
        yield Heartbeat(
            trade_date=bars[index].trade_date,
            support=support,
            resistance=resistance,
            exit_direction=direction,
        )


class HeartbeatRule(AlertRule):
    def scan(self, history: TickerHistory, since: date, watch: Watch) -> None:
        watch.ready = len(history.bars) > HEARTBEAT_LOOKBACK
        for level in heartbeats(history.bars):
            if level.trade_date == watch.as_of:
                watch.heartbeat = level
            if level.trade_date >= since and level.exit_direction is not None:
                watch.alerts.append(level.trade_date)
                watch.heartbeat_exits[level.trade_date] = level.exit_direction
