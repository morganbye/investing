import io
import json
import unittest
from contextlib import redirect_stdout
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

from backend.cli import main
from backend.db import DuckDBStorage
from backend.db.daily_prices import upsert_yahoo_daily_prices
from backend.engine.signals import load_strategy
from backend.providers.historical_prices import PriceBar
from backend.providers.yahoo_finance import YahooListing


class StrategyTests(unittest.TestCase):
    def test_shared_plan_definitions_validate(self):
        self.assertEqual([load_strategy(str(index)).id for index in range(1, 7)], list(range(1, 7)))

    def test_golden_cross_signal_and_next_open_execution(self):
        first_day = date(2025, 1, 1)
        closes = [100] * 200 + [150, 150, 1, 1, 1, 1]
        bars = []
        for index, close in enumerate(closes):
            day = first_day + timedelta(days=index)
            timestamp = datetime(day.year, day.month, day.day, 20, tzinfo=UTC)
            # The raw price is twice the adjusted price. The entry open
            # differs from the entry day's close to test execution timing.
            opening = 240 if index == 201 else close * 2
            bars.append(PriceBar(timestamp, opening, close * 2, close * 2, close * 2, close, None))

        def day_at(index):
            return (first_day + timedelta(days=index)).isoformat()

        with TemporaryDirectory() as directory:
            database = Path(directory) / "prices.duckdb"
            upsert_yahoo_daily_prices(
                DuckDBStorage(database),
                [("AAA", bars, YahooListing("NMS", "America/New_York", "EQUITY", "USD"))],
                fetched_at=datetime(2026, 1, 1, 20, tzinfo=UTC),
            )

            def run(command, *args):
                output = io.StringIO()
                with redirect_stdout(output):
                    self.assertEqual(main(["--db", str(database), command, "AAA", "--strategy", "6", *args]), 0)
                return json.loads(output.getvalue())

            warmup = run("signals", "--end", day_at(200))
            self.assertEqual(warmup["events"], {})
            self.assertEqual(warmup["target_weights"], {})

            entry = run("signals", "--end", day_at(201))
            self.assertEqual(entry["events"], {"AAA": "golden_cross"})
            self.assertEqual(entry["target_weights"], {"AAA": "1"})
            hold = run("signals", "--end", day_at(202))
            self.assertEqual(hold["events"], {})
            self.assertEqual(hold["target_weights"], {"AAA": "1"})

            backtest = run("backtest", "--start", day_at(200), "--initial-capital", "12000")
            entry_trade, exit_trade = backtest["trades"]
            self.assertEqual(entry_trade["signal_date"], day_at(200))
            self.assertEqual(entry_trade["trade_date"], day_at(201))
            self.assertEqual(Decimal(backtest["valuations"][1]["equity"]), Decimal(15000))
            self.assertEqual(exit_trade["signal_date"], day_at(203))
            self.assertEqual(exit_trade["trade_date"], day_at(204))
            self.assertLess(Decimal(exit_trade["notional"]), 0)

            with_cost = run(
                "backtest", "--start", day_at(200),
                "--initial-capital", "12000", "--cost-bps", "10",
            )
            for trade in with_cost["trades"]:
                self.assertEqual(Decimal(trade["cost"]), abs(Decimal(trade["notional"])) / 1000)
            self.assertTrue(all(Decimal(value["cash"]) >= 0 for value in with_cost["valuations"]))
            self.assertLess(Decimal(with_cost["total_return"]), Decimal(backtest["total_return"]))
