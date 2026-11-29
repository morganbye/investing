"""Evaluate declarative eligibility, ranking, and crossover rules at the close."""

import operator
import tomllib
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, PositiveInt, model_validator

from .indicators import Indicator, Series

DEFAULT_STRATEGIES = Path(__file__).resolve().parents[3] / "strategies.toml"
OPERATORS = {">": operator.gt, "<": operator.lt, ">=": operator.ge, "<=": operator.le}


class Rule(BaseModel, extra="forbid"):
    left: str
    operator: Literal[">", "<", ">=", "<="]
    right: str | Decimal


class Selection(BaseModel, extra="forbid"):
    rank_by: str
    order: Literal["ascending", "descending"] = "descending"
    top_n: PositiveInt


class Crossover(BaseModel, extra="forbid"):
    fast: str
    slow: str


class Allocation(BaseModel, extra="forbid"):
    method: Literal["equal_weight", "equal_weight_universe", "equal_weight_slots", "inverse_volatility"]
    slots: PositiveInt | None = None
    indicator: str | None = None
    max_weight: Decimal = Field(default=Decimal(1), gt=0, le=1)


class Strategy(BaseModel, extra="forbid"):
    id: PositiveInt
    description: str
    indicators: dict[str, Indicator]
    eligibility: list[Rule] = Field(default_factory=list)
    selection: Selection | None = None
    crossover: Crossover | None = None
    allocation: Allocation
    rebalance: Literal["daily", "weekly", "monthly"]

    @model_validator(mode="after")
    def validate_references(self):
        if "adjusted_close" in self.indicators:
            raise ValueError("adjusted_close is a reserved name")
        references = {rule.left for rule in self.eligibility}
        references.update(rule.right for rule in self.eligibility if isinstance(rule.right, str))
        if self.selection:
            references.add(self.selection.rank_by)
        if self.crossover:
            fast = self.indicators.get(self.crossover.fast)
            slow = self.indicators.get(self.crossover.slow)
            if not fast or not slow or fast.type != "sma" or slow.type != "sma" or fast.window >= slow.window:
                raise ValueError("Crossover requires two SMAs with fast window < slow window")
        if self.allocation.method == "inverse_volatility":
            if self.allocation.indicator not in self.indicators:
                raise ValueError("Inverse volatility requires a configured indicator")
        if self.allocation.method == "equal_weight_slots":
            if not self.selection or not self.allocation.slots or self.selection.top_n > self.allocation.slots:
                raise ValueError("Slot allocation requires selection with top_n <= slots")
        unknown = references - self.indicators.keys() - {"adjusted_close"}
        if unknown:
            raise ValueError(f"Unknown indicator references: {sorted(unknown)}")
        return self


def load_strategy(name: str, path: Path = DEFAULT_STRATEGIES) -> Strategy:
    with path.open("rb") as source:
        definitions = tomllib.load(source)
    for key, definition in definitions.items():
        if name == key or name == str(definition.get("id")):
            return Strategy.model_validate(definition)
    raise ValueError(f"Unknown strategy: {name}")


@dataclass
class Signal:
    as_of: date
    selected: list[str]
    indicators: dict[str, dict[str, Decimal]]
    events: dict[str, Literal["golden_cross", "death_cross"]]


def evaluate_signals(
    strategy: Strategy, series: Series, universe: tuple[str, ...]
) -> Iterator[Signal]:
    dates = sorted({day for ticker in universe for day in series.get(ticker, {})})
    previous = {}
    active = set()
    for day in dates:
        snapshot = {ticker: series.get(ticker, {}).get(day, {}) for ticker in universe}
        events = {}
        selected = []
        for ticker, values in snapshot.items():
            if strategy.crossover and day in series.get(ticker, {}):
                fast = values.get(strategy.crossover.fast)
                slow = values.get(strategy.crossover.slow)
                prior = previous.get(ticker)
                if fast is None or slow is None:
                    previous.pop(ticker, None)
                    active.discard(ticker)
                else:
                    spread = fast - slow
                    if prior is not None and prior <= 0 < spread and ticker not in active:
                        active.add(ticker)
                        events[ticker] = "golden_cross"
                    elif prior is not None and prior >= 0 > spread:
                        active.discard(ticker)
                        events[ticker] = "death_cross"
                    previous[ticker] = spread

            if strategy.crossover and ticker not in active:
                continue
            if not values or not all(name in values for name in strategy.indicators):
                continue
            if all(
                OPERATORS[rule.operator](
                    values[rule.left], values[rule.right] if isinstance(rule.right, str) else rule.right
                )
                for rule in strategy.eligibility
            ):
                indicator = strategy.allocation.indicator
                if strategy.allocation.method != "inverse_volatility" or values[indicator] > 0:
                    selected.append(ticker)
        if strategy.selection:
            selection = strategy.selection
            direction = -1 if selection.order == "descending" else 1
            selected.sort(key=lambda ticker: (direction * snapshot[ticker][selection.rank_by], ticker))
            selected = selected[:selection.top_n]
        yield Signal(day, selected, snapshot, events)
