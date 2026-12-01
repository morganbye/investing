"""Register daily-close alert rules."""

from .base import Watch as Watch
from .crossover import CrossoverRule
from .heartbeat import HeartbeatRule
from .processor import AlertProcessor
from .rollover import RolloverRule

ALERT_RULES = {
    "crossover": CrossoverRule(crossing_days=20, reference_days=200),
    "rollover": RolloverRule(),
    "heartbeat": HeartbeatRule(),
    "bearish_crossover": CrossoverRule(crossing_days=50, reference_days=20),
}

alert_processor = AlertProcessor(ALERT_RULES)
