import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import date
from unittest.mock import patch

from backend.cli import main


class FetchSelectionTests(unittest.TestCase):
    def request_for(self, *args):
        with (
            patch("backend.ingest.YFinanceProvider") as provider,
            patch("backend.ingest.upsert_yahoo_daily_prices", return_value={}),
            redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(main(list(args)), 0)
        return provider.return_value.fetch_with_listings.call_args.args[0]

    def test_fetch_defaults_to_first_three_sector_etfs(self):
        request = self.request_for("fetch")
        self.assertEqual(request.tickers, ("ZXLK.TO", "XLK", "ZXLF.TO", "XLF", "ZXLE.TO", "XLE"))

    def test_all_sectors_uses_configured_order(self):
        request = self.request_for("fetch", "--all-sectors")
        self.assertEqual(
            request.tickers,
            (
                "ZXLK.TO", "XLK", "ZXLF.TO", "XLF", "ZXLE.TO", "XLE",
                "ZXLV.TO", "XLV", "ZXLI.TO", "XLI", "ZXLU.TO", "XLU", "ZXLB.TO", "XLB",
                "ZXLR.TO", "XLRE", "ZXLY.TO", "XLY", "ZXLP.TO", "XLP", "ZXLC.TO", "XLC",
                "CGL-C.TO", "GLD", "SVR-C.TO", "SLV", "BTCC-B.TO", "IBIT",
            ),
        )

    def test_explicit_tickers_and_dates(self):
        request = self.request_for(
            "fetch", "AAPL", "VFV.TO", "--start", "2026-01-05", "--end", "2026-01-10"
        )
        self.assertEqual(request.tickers, ("AAPL", "VFV.TO"))
        self.assertEqual(request.start, date(2026, 1, 5))
        self.assertEqual(request.end, date(2026, 1, 10))

    def test_explicit_sector_ticker_fetches_both_listings_once(self):
        canadian_first = self.request_for("fetch", "zxlk.to", "XLK")
        self.assertEqual(canadian_first.tickers, ("ZXLK.TO", "XLK"))
        us_first = self.request_for("fetch", "xlk")
        self.assertEqual(us_first.tickers, ("XLK", "ZXLK.TO"))

    def test_explicit_watchlist_proxy_fetches_both_listings_once(self):
        request = self.request_for("fetch", "ibit", "btcc-b.to")
        self.assertEqual(request.tickers, ("IBIT", "BTCC-B.TO"))

    def test_all_sectors_conflicts_with_explicit_tickers(self):
        for args in (["AAPL", "--all-sectors"], ["--all-sectors", "AAPL"]):
            with self.subTest(args=args):
                stderr = io.StringIO()
                with redirect_stderr(stderr), self.assertRaises(SystemExit) as error:
                    main(["fetch", *args])
                self.assertEqual(error.exception.code, 2)
                self.assertIn("not allowed with argument", stderr.getvalue())

    def test_demo_still_fetches_qqq(self):
        request = self.request_for("demo")
        self.assertEqual(request.tickers, ("QQQ",))
        self.assertEqual(request.period, "2y")
