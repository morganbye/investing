import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from backend.db import DuckDBStorage
from backend.db.daily_prices import upsert_yahoo_daily_prices
from backend.ingest import ingest_sector_prices
from fastapi import HTTPException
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

    def test_startup_refresh_reuses_only_successful_recent_results(self):
        with (
            patch("backend.main._refresh_result", None),
            patch("backend.main.monotonic", side_effect=[100, 102, 401, 402]),
            patch("backend.main.ingest_sector_prices", return_value={"ZXLK.TO": 5}) as ingest,
        ):
            refresh_daily_prices(reuse_recent=True)
            refresh_daily_prices(reuse_recent=True)
            self.assertEqual(ingest.call_count, 1)
            refresh_daily_prices(reuse_recent=True)
            self.assertEqual(ingest.call_count, 2)


    def test_same_day_bar_requires_fetch_to_start_after_regular_close(self):
        session_close = datetime(2026, 11, 30, 21, tzinfo=UTC)
        listing = YahooListing("TOR", "America/Toronto", "ETF", "CAD", session_close)
        bar = PriceBar(session_close - timedelta(hours=5), 10, 13, 9, 11, 11, 100)
        with TemporaryDirectory() as directory:
            database = DuckDBStorage(Path(directory) / "prices.duckdb")
            for minutes, expected_count in [(-1, 0), (1, 1)]:
                counts = upsert_yahoo_daily_prices(
                    database, [("ZXLK.TO", [bar], listing)],
                    fetched_at=session_close + timedelta(minutes=2),
                    fetch_started_at=session_close + timedelta(minutes=minutes),
                )
                self.assertEqual(counts, {"ZXLK.TO": expected_count})

    def test_incomplete_startup_refresh_is_not_reused(self):
        with (
            patch("backend.main._refresh_result", None),
            patch(
                "backend.main.ingest_sector_prices",
                side_effect=[{"ZXLK.TO": 0}, {"ZXLK.TO": 5}],
            ) as ingest,
        ):
            with self.assertRaises(HTTPException) as error:
                refresh_daily_prices(reuse_recent=True)
            self.assertEqual(error.exception.status_code, 502)
            self.assertEqual(refresh_daily_prices(reuse_recent=True), {"ZXLK.TO": 5})
            self.assertEqual(ingest.call_count, 2)
