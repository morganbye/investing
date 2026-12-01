"""Load, validate, and save alert configuration."""

import json
import tomllib
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal

from pydantic import BaseModel, field_validator, model_validator

from .alerts import ALERT_RULES

CONFIG_PATH = Path(__file__).resolve().parents[2] / "recommendations.toml"


class RuleSettings(BaseModel, extra="forbid"):
    enabled: bool
    tickers: Literal["all"] | list[str]

    @model_validator(mode="after")
    def normalize_tickers(self):
        if isinstance(self.tickers, list):
            self.tickers = list(dict.fromkeys(ticker.strip().upper() for ticker in self.tickers))
            if not self.tickers or "" in self.tickers:
                raise ValueError('Provide one or more ticker symbols, or use "all".')
        return self


class RecommendationSettings(BaseModel, extra="forbid"):
    rules: dict[str, RuleSettings]

    @field_validator("rules")
    @classmethod
    def validate_names(cls, rules: dict[str, RuleSettings]) -> dict[str, RuleSettings]:
        unknown = rules.keys() - ALERT_RULES.keys()
        if unknown:
            raise ValueError(f"Unknown alert rules: {', '.join(sorted(unknown))}")
        return rules


def load_rules(symbols: tuple[str, ...], *, path: Path = CONFIG_PATH) -> dict[str, RuleSettings]:
    with path.open("rb") as config:
        rules = RecommendationSettings.model_validate(tomllib.load(config)).rules
    validate_rule_scopes(rules, symbols)
    return rules


def validate_rule_scopes(rules: dict[str, RuleSettings], symbols: tuple[str, ...]) -> None:
    for rule, settings in rules.items():
        if settings.tickers != "all":
            unknown = set(settings.tickers) - set(symbols)
            if unknown:
                raise ValueError(f"Unknown watchlist symbols for {rule}: {', '.join(sorted(unknown))}")


def save_rules(rules: dict[str, RuleSettings], *, path: Path = CONFIG_PATH) -> None:
    # Write in the same directory so readers see either the old or new file.
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
        try:
            file.write("# Set tickers to \"all\" or list specific watchlist symbols.\n[rules]\n")
            for rule, settings in rules.items():
                enabled = str(settings.enabled).lower()
                tickers = json.dumps(settings.tickers, ensure_ascii=False)
                file.write(f"\n[rules.{rule}]\nenabled = {enabled}\ntickers = {tickers}\n")
            file.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
