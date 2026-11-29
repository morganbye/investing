import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from backend.db import DuckDBStorage
from backend.ingest import ingest_sector_prices
from backend.main import app, refresh_daily_prices, storage
from backend.providers.historical_prices import PriceBar
from backend.providers.yahoo_finance import YahooListing


class SectorIngestTests(unittest.TestCase):
    def test_refresh_counts_and_same_day_upsert(self):
        now = datetime(2026, 11, 29, 15, tzinfo=UTC)
        timestamp = now - timedelta(days=2)
        listing = YahooListing("TOR", "America/Toronto", "ETF", "CAD")
        first_bar = PriceBar(timestamp, 10, 13, 9, 11, 11, 100)
        revised_bar = PriceBar(timestamp, 10, 13, 9, 12, 12, 100)

        with (
            TemporaryDirectory() as directory,
            patch("backend.ingest.datetime") as clock,
            patch("backend.ingest.YFinanceProvider") as provider,
        ):
            clock.now.return_value = now
            database = DuckDBStorage(Path(directory) / "prices.duckdb")
            fetch = provider.return_value.fetch_with_listings
            fetch.side_effect = [
                [("ZXLK.TO", [first_bar], listing)],
                [("ZXLK.TO", [revised_bar], listing)],
            ]
            first_counts = ingest_sector_prices(storage=database)
            counts = ingest_sector_prices(storage=database)
            request = fetch.call_args.args[0]
            self.assertEqual(request.end, now.date())
            self.assertEqual(request.start, now.date() - timedelta(days=28))
            self.assertEqual(counts, first_counts)
            self.assertEqual(set(counts), set(request.tickers))
            self.assertEqual(counts["ZXLK.TO"], 1)
            self.assertEqual(counts["XLK"], 0)
            self.assertEqual(counts["ZXLF.TO"], 0)
            rows = database.load("SELECT close_price FROM daily_prices")
            self.assertEqual([row["close_price"] for row in rows], [12])

    def test_api_refresh_delegates_and_returns_counts(self):
        self.assertIn("post", app.openapi()["paths"]["/daily-prices/refresh"])
        with patch("backend.main.ingest_sector_prices", return_value={"ZXLK.TO": 5}) as ingest:
            self.assertEqual(refresh_daily_prices(), {"ZXLK.TO": 5})
        ingest.assert_called_once_with(storage=storage)
