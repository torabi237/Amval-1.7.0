"""آزمون گزارش سلامت داده: تراز، کف اسقاط، سال بسته‌شده و داده خراب."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import tempfile
import unittest

from core.depreciation import Asset, CostEntry
from database.db_manager import DatabaseManager
from services.fiscal_service import FiscalService
from services.health_service import HealthService


def sample(tag="T-1"):
    return Asset("001", "ساختمان اداری", "1404/01/01", "1404/01/01", 120000,
                 useful_life=5, asset_group="building", tag_number=tag,
                 cost_entries=[CostEntry("C1", "تکمیل", "1405/06/16", 60000, useful_life=5)])


class HealthServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = DatabaseManager(Path(self.temp.name) / "assets.db")
        self.db.add_asset(sample())

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def scan(self, year=1405):
        return HealthService(self.db.conn, year).scan()

    def test_clean_open_year_has_no_findings(self):
        result = self.scan()
        self.assertEqual(result.asset_count, 1)
        self.assertEqual(result.findings, [])

    def test_missing_tag_and_group_are_warnings_not_errors(self):
        self.db.conn.execute("UPDATE assets SET tag_number='', asset_group='unclassified'")
        result = self.scan()
        codes = {item.code for item in result.findings}
        self.assertTrue({"missing_tag", "unclassified_group"}.issubset(codes))
        self.assertFalse(result.has_critical)

    def test_salvage_above_cost_is_detected(self):
        self.db.conn.execute("UPDATE assets SET salvage=200000")
        result = self.scan()
        self.assertTrue(result.has_critical)
        self.assertIn("salvage_above_cost", {item.code for item in result.findings})

    def test_invalid_purchase_date_is_reported_without_crashing(self):
        self.db.conn.execute("UPDATE assets SET purchase_date='تاریخ نامعتبر'")
        result = self.scan()
        self.assertTrue(result.has_critical)
        self.assertIn("invalid_purchase_date", {item.code for item in result.findings})

    def test_future_asset_is_not_part_of_the_year(self):
        self.db.add_asset(Asset("002", "خرید آینده", "1406/01/01", "1406/01/01", 50000,
                                useful_life=5, asset_group="building", tag_number="T-2"))
        self.assertEqual(self.scan().asset_count, 1)

    def test_closed_year_uses_frozen_values_and_matches_period_totals(self):
        fiscal = FiscalService(self.db)
        fiscal.close_year(1404)
        fiscal.close_year(1405)
        self.assertEqual(self.scan(1405).findings, [])
        self.db.conn.execute("UPDATE fiscal_periods SET total_book_value = total_book_value + 10 "
                             "WHERE fiscal_year = 1405")
        result = self.scan(1405)
        self.assertIn("period_total_mismatch", {item.code for item in result.findings})

    def test_corrupt_frozen_row_is_detected(self):
        fiscal = FiscalService(self.db)
        fiscal.close_year(1404)
        fiscal.close_year(1405)
        self.db.conn.execute("UPDATE fiscal_assets SET values_json='[]' WHERE fiscal_year=1405")
        result = self.scan(1405)
        self.assertIn("invalid_frozen_row", {item.code for item in result.findings})


if __name__ == "__main__":
    unittest.main()
