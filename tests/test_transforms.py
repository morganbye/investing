import unittest
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from backend.db import DuckDBStorage
from backend.db.daily_prices import upsert_yahoo_daily_prices
from backend.main import daily_prices, transform_daily_prices
from backend.providers.historical_prices import PriceBar
from backend.providers.yahoo_finance import YahooListing


class PriceTransformTests(unittest.TestCase):
    def test_moving_average_uses_prior_trading_bars_per_ticker(self):
        listing = YahooListing("NMS", "America/New_York", "EQUITY", "USD")
        friday, monday, tuesday = (date(2026, 1, day) for day in (9, 12, 13))

        def bar(day, close):
            return PriceBar(
                datetime(day.year, day.month, day.day, 20, tzinfo=UTC),
                close, close, close, close, close * 2, None,
            )

        with TemporaryDirectory() as directory:
            database = DuckDBStorage(Path(directory) / "prices.duckdb")
            upsert_yahoo_daily_prices(
                database,
                [
                    ("AAA", [bar(friday, 10), bar(monday, 15), bar(tuesday, 20)], listing),
                    ("BBB", [bar(monday, 100), bar(tuesday, 200)], listing),
                ],
                fetched_at=datetime(2026, 1, 14, 20, tzinfo=UTC),
            )

            with patch("backend.main.storage", database):
                points = transform_daily_prices(
                    ["bbb", "aaa"], monday, tuesday, "moving_average", 2,
                )
                prices = daily_prices(["aaa", "bbb"], monday, tuesday)

        self.assertEqual(
            [(point.ticker, point.trade_date, point.value) for point in points],
            [("AAA", monday, Decimal("12.5"))],
        )
        self.assertEqual(
            [(price.ticker, price.trade_date) for price in prices],
            [("AAA", monday), ("BBB", monday)],
        )
