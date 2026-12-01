import unittest
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi import HTTPException

from backend.alerts import alert_processor
from backend.models import DailyPrice
from backend.main import daily_heartbeats, recommendation_rules, recommendations, update_recommendation_rules
from backend.recommendations import RecommendationSettings, load_rules, save_rules

SCOPES = {"crossover": ["ZXLC.TO"], "rollover": ["ZXLP.TO"]}


def prices(ticker, closes):
    start = date(2025, 1, 1)
    return [
        DailyPrice(
            ticker=ticker,
            trade_date=start + timedelta(days=index),
            quote_currency="CAD",
            close_price=Decimal(close),
            open_price=None,
            high_price=None,
            low_price=None,
            adjusted_close=None,
            volume=None,
            dividend_per_share=None,
            capital_gain_per_share=None,
            split_ratio=None,
            fetch_date=start,
        )
        for index, close in enumerate(closes)
    ]


class RecommendationsTests(unittest.TestCase):
    def test_crossover_requires_two_averages_and_only_fires_on_crossing(self):
        bars = prices("ZXLC.TO", [100] * 200 + [101, 102])
        since = bars[199].trade_date
        self.assertFalse(alert_processor.evaluate(bars[:200], since, SCOPES)[0].ready)
        watch, missing = alert_processor.evaluate(bars, since, SCOPES)
        self.assertEqual(watch.alerts, [bars[200].trade_date])
        self.assertIsNone(missing.as_of)
        self.assertEqual(alert_processor.evaluate(bars, bars[-1].trade_date, SCOPES)[0].alerts, [])

    def test_bearish_crossover_fires_once_when_sma50_moves_strictly_above_sma20(self):
        scopes = {"bearish_crossover": ["ZXLP.TO"]}
        bars = prices("ZXLP.TO", [100] * 50 + [101, 99, 98, 97])
        since = bars[49].trade_date
        self.assertFalse(alert_processor.evaluate(bars[:50], since, scopes)[0].ready)
        self.assertEqual(alert_processor.evaluate(bars[:52], since, scopes)[0].alerts, [])
        watch = alert_processor.evaluate(bars, since, scopes)[0]
        self.assertTrue(watch.ready)
        self.assertGreater(watch.sma50, watch.sma20)
        self.assertEqual(watch.alerts, [bars[52].trade_date])

    def test_rollover_requires_two_falling_sessions_and_only_fires_once(self):
        bars = prices("ZXLP.TO", list(range(100, 130)) + [100, 99, 98])
        since = bars[0].trade_date
        self.assertEqual(alert_processor.evaluate(bars[:-2], since, SCOPES)[1].alerts, [])
        self.assertEqual(alert_processor.evaluate(bars, since, SCOPES)[1].alerts, [bars[-2].trade_date])

    def test_rising_average_does_not_trigger_on_a_lower_close(self):
        bars = prices("ZXLP.TO", list(range(100, 130)) + [121, 120])
        self.assertEqual(alert_processor.evaluate(bars, bars[0].trade_date, SCOPES)[1].alerts, [])

    def test_heartbeat_exits_share_chart_levels_and_do_not_repeat(self):
        scopes = {"heartbeat": ["ZXLP.TO"]}
        range_closes = ([100, 103, 106, 103] * 8)
        for direction, breakout, continuation in [("below", 99, 98), ("above", 107, 108)]:
            with self.subTest(direction=direction):
                bars = prices("ZXLP.TO", range_closes + [breakout, continuation])
                exit_date = bars[-2].trade_date
                watch = alert_processor.evaluate(bars, exit_date, scopes)[0]
                self.assertTrue(watch.ready)
                self.assertEqual(watch.alerts, [exit_date])
                self.assertEqual(watch.heartbeat_exits, {exit_date: direction})
                self.assertEqual(alert_processor.evaluate(bars, bars[-1].trade_date, scopes)[0].alerts, [])
                with patch("backend.main.load_daily_prices", return_value=bars[-33:]):
                    levels = daily_heartbeats("ZXLP.TO", exit_date, bars[-1].trade_date + timedelta(days=1))
                self.assertEqual(
                    [(level.trade_date, level.support, level.resistance, level.exit_direction) for level in levels],
                    [(exit_date, Decimal(100), Decimal(106), direction)],
                )

    def test_latest_heartbeat_close_inside_or_on_boundary_is_not_an_exit(self):
        scopes = {"heartbeat": ["ZXLP.TO"]}
        for close in (100, 103, 106):
            with self.subTest(close=close):
                bars = prices("ZXLP.TO", [100, 103, 106, 103] * 8 + [close])
                watch = alert_processor.evaluate(bars, bars[-1].trade_date, scopes)[0]
                self.assertEqual(watch.alerts, [])
                self.assertEqual(watch.heartbeat_exits, {})
                self.assertEqual(watch.heartbeat.trade_date, bars[-1].trade_date)
                self.assertIsNone(watch.heartbeat.exit_direction)

    def test_heartbeat_requires_history_and_repeated_swings(self):
        scopes = {"heartbeat": ["ZXLP.TO"]}
        bars = prices("ZXLP.TO", list(range(100, 133)))
        since = bars[0].trade_date
        self.assertFalse(alert_processor.evaluate(bars[:31], since, scopes)[0].ready)
        watch = alert_processor.evaluate(bars, since, scopes)[0]
        self.assertTrue(watch.ready)
        self.assertEqual(watch.alerts, [])
        self.assertIsNone(watch.heartbeat)


    def test_config_supports_all_tickers_and_excludes_paused_rules(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "recommendations.toml"
            path.write_text(
                '[rules.crossover]\nenabled = true\ntickers = "all"\n'
                '[rules.rollover]\nenabled = false\ntickers = [" zxlp.to "]\n'
            )
            symbols = ("ZXLC.TO", "ZXLP.TO")
            rules = load_rules(symbols, path=path)
            with self.assertRaises(ValueError):
                load_rules(("ZXLC.TO",), path=path)
        self.assertEqual(rules["rollover"].tickers, ["ZXLP.TO"])
        with (
            patch("backend.main._recommendation_configuration", return_value=(symbols, rules)),
            patch("backend.main.load_daily_prices", return_value=[]),
        ):
            watches = recommendations()
        self.assertEqual([(watch.ticker, watch.rule) for watch in watches], [
            ("ZXLC.TO", "crossover"), ("ZXLP.TO", "crossover"),
        ])


    def test_rule_settings_save_and_reload_and_reject_unknown_tickers(self):
        symbols = ("ZXLC.TO", "ZXLP.TO", "XLC")
        settings = RecommendationSettings.model_validate({"rules": {
            "crossover": {"enabled": False, "tickers": "all"},
            "rollover": {"enabled": True, "tickers": [" zxlp.to ", "xlc"]},
            "heartbeat": {"enabled": True, "tickers": "all"},
        }})
        invalid = RecommendationSettings.model_validate({"rules": {
            "crossover": {"enabled": True, "tickers": ["INVALID"]},
        }})
        with TemporaryDirectory() as directory:
            path = Path(directory) / "recommendations.toml"
            with (
                patch("backend.main._recommendation_symbols", return_value=symbols),
                patch("backend.main.save_rules", side_effect=lambda rules: save_rules(rules, path=path)),
                patch("backend.main.load_rules", side_effect=lambda symbols: load_rules(symbols, path=path)),
            ):
                self.assertEqual(update_recommendation_rules(settings), recommendation_rules())
                self.assertEqual(recommendation_rules()["rollover"].tickers, ["ZXLP.TO", "XLC"])
                with self.assertRaises(HTTPException) as error:
                    update_recommendation_rules(invalid)
                self.assertEqual(error.exception.status_code, 422)
                self.assertEqual(recommendation_rules(), settings.rules)


    def test_recommendation_history_defaults_to_28_days_and_can_include_older_exits(self):
        ticker = "ZXLC.TO"
        bars = prices(ticker, [100] * 200 + [101])
        exit_date = bars[-1].trade_date
        today = exit_date + timedelta(days=35)
        settings = RecommendationSettings.model_validate({"rules": {
            "crossover": {"enabled": True, "tickers": [ticker]},
        }})
        with (
            patch("backend.main.datetime") as clock,
            patch("backend.main._recommendation_configuration", return_value=((ticker,), settings.rules)),
            patch("backend.main.load_daily_prices", return_value=bars) as load,
        ):
            clock.now.return_value = datetime.combine(today, datetime.min.time())
            self.assertEqual(recommendations()[0].alerts, [])
            self.assertEqual(load.call_args.args[2], today - timedelta(days=27))
            self.assertEqual(recommendations(days=90)[0].alerts, [exit_date])
            self.assertEqual(load.call_args.args[2], today - timedelta(days=89))
