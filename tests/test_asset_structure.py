"""آزمون قواعد مالی تأییدشده، مهاجرت، هزینه مستقل و تحویل."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from contextlib import closing
from dataclasses import replace
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from openpyxl import load_workbook
from PyQt6.QtWidgets import QApplication, QDialog
from core.depreciation import Asset, CostEntry, calculate, active_months
from database.db_manager import DatabaseManager, DuplicateAssetError, SCHEMA
from services.io_service import export_template, import_assets, _export_row


def example(**changes):
    return replace(Asset("A001", "ساختمان", "1402/01/01", "1405/10/01", 120000,
        prior_depreciation=24000, useful_life=10, asset_group="building"), **changes)


class DepreciationRuleTests(unittest.TestCase):
    def test_fifteenth_included_sixteenth_excluded_and_year_boundary(self):
        for date, months in (("1405/02/15", 11), ("1405/02/16", 10), ("1405/01/15", 12),
                             ("1405/12/15", 1), ("1405/12/16", 0), ("1404/12/16", 12)):
            with self.subTest(date=date):
                self.assertEqual(active_months(date, 1405), months)
                result = calculate(example(purchase_date=date, prior_depreciation=0), 1405)
                self.assertEqual(result.depreciation, months * 1000)

    def test_purchase_date_controls_start_even_if_operation_is_later(self):
        asset = example(purchase_date="1405/02/15", prior_depreciation=0)
        self.assertEqual(calculate(asset, 1405).months_active, 11)

    def test_opening_balance_is_not_recomputed_and_carries_forward(self):
        asset = example()
        first = calculate(asset, 1405)
        second = calculate(asset, 1406)
        self.assertEqual((first.accumulated_start, first.depreciation, first.accumulated_end), (24000, 12000, 36000))
        self.assertEqual((second.accumulated_start, second.depreciation, second.accumulated_end), (36000, 12000, 48000))
        self.assertEqual(asset.prior_depreciation, 24000)

    def test_life_takes_priority_over_rounded_rate(self):
        asset = example(cost=360000, prior_depreciation=0, useful_life=3, rate=33, asset_group="software")
        self.assertEqual(calculate(asset, 1405).depreciation, 120000)

    def test_non_depreciable_land_and_rights_keep_book_value(self):
        for group in ("land", "rights"):
            asset = example(asset_group=group, prior_depreciation=0, useful_life=0)
            result = calculate(asset, 1405)
            self.assertEqual((result.depreciation, result.book_value_end), (0, 120000))
            self.assertIn("غیرمشمول", result.note)
            self.assertEqual(_export_row(asset, result)[8], "غیرمشمول استهلاک")
            self.assertIsNone(_export_row(asset, result)[10])

    def test_independent_cost_dates_and_reserves(self):
        asset = example(cost_entries=[
            CostEntry("C1", "مرحله قبلی", "1404/02/01", 60000, prior_depreciation=6000, useful_life=10),
            CostEntry("C2", "مرحله جدید", "1405/06/16", 120000, useful_life=10)])
        result = calculate(asset, 1405)
        self.assertEqual(result.cost_total, 300000)
        self.assertEqual(result.accumulated_start, 30000)
        self.assertEqual(result.depreciation, 12000 + 6000 + 6000)
        self.assertEqual(result.book_value_end, 246000)

    def test_future_cost_not_added_to_current_year(self):
        asset = example(cost_entries=[CostEntry("C1", "آینده", "1406/01/01", 60000, useful_life=10)])
        self.assertEqual(calculate(asset, 1405).cost_total, 120000)
        self.assertNotIn("سال آینده", calculate(asset, 1405).note)
        self.assertEqual(calculate(asset, 1406).depreciation, 18000)

    def test_no_recalculation_before_1405_and_no_negative_book_value(self):
        with self.assertRaises(ValueError):
            calculate(example(), 1404)
        result = calculate(example(prior_depreciation=119000), 1405)
        self.assertEqual((result.depreciation, result.book_value_end), (1000, 0))
        self.assertEqual(calculate(example(prior_depreciation=119000), 1406).depreciation, 0)

    def test_declining_balance_carries_opening_balance(self):
        asset = example(method="DB", rate=20, useful_life=0)
        first, second = calculate(asset, 1405), calculate(asset, 1406)
        self.assertEqual(first.depreciation, 19200)
        self.assertEqual(second.depreciation, 15360)
        self.assertEqual(second.book_value_start, first.book_value_end)

    def test_invalid_new_purchase_historical_reserve_and_nonfinite_cost(self):
        for changes in ({"purchase_date": "1405/01/01"}, {"cost": float("nan")}, {"prior_months": 2.5}):
            with self.assertRaises(ValueError):
                example(**changes).validate()


class AssetPersistenceTests(unittest.TestCase):
    def setUp(self):
        self.db = DatabaseManager(":memory:")
        self.db.add_asset(example(tag_number="۲/۲۲۲۲۲۲"))

    def tearDown(self):
        self.db.close()

    def test_label_is_text_optional_unique_and_independent_of_identity(self):
        asset = self.db.get_asset("A001")
        self.assertEqual(asset.tag_number, "2/222222")
        self.db.add_asset(example(asset_code="A002"))
        self.db.add_asset(example(asset_code="A003"))
        with self.assertRaises(DuplicateAssetError):
            self.db.add_asset(example(asset_code="A004", tag_number="2/222222"))
        self.assertFalse(self.db.exists("A004"))

    def test_transfer_history_and_reverting_to_public(self):
        asset = self.db.get_asset("A001")
        self.db.update_asset(replace(asset, custody_kind="person", custodian="شخص اول", custody_date="1405/01/10"))
        self.db.update_asset(replace(asset, custody_kind="person", custodian="شخص دوم", custody_date="1405/03/10"))
        self.db.update_asset(replace(asset, custody_kind="public", custody_date="1405/04/10"))
        self.assertEqual([r["custodian"] for r in self.db.custody_history("A001")], ["", "شخص اول", "شخص دوم", ""])
        self.assertEqual(self.db.get_asset("A001").custody_kind, "public")

    def test_transfer_before_latest_is_rejected_without_changes(self):
        asset = self.db.get_asset("A001")
        self.db.update_asset(replace(asset, custody_kind="person", custodian="اول", custody_date="1405/03/10"))
        with self.assertRaises(ValueError):
            self.db.update_asset(replace(asset, custody_kind="person", custodian="دوم", custody_date="1405/02/10"))
        self.assertEqual(self.db.get_asset("A001").custodian, "اول")
        self.assertEqual(len(self.db.custody_history("A001")), 2)

    def test_cost_import_idempotency_preserves_absent_costs_and_delete_cascades(self):
        self.db.save_cost_entry("A001", CostEntry("C1", "تکمیل", "1405/06/16", 60000, useful_life=10))
        asset = example(cost_entries=[CostEntry("C2", "تکمیل دوم", "1405/07/15", 120000, useful_life=10)])
        self.db.upsert_many([asset], True)
        self.db.upsert_many([asset], True)
        self.assertEqual(len(self.db.get_asset("A001").cost_entries), 2)
        self.assertEqual(self.db.get_asset("A001").cost, 120000)
        self.db.delete_assets(["A001"])
        self.assertEqual(self.db.conn.execute("SELECT count(*) FROM asset_costs").fetchone()[0], 0)
        self.assertEqual(self.db.conn.execute("SELECT count(*) FROM custody_history").fetchone()[0], 0)

    def test_update_asset_drops_cost_layers_removed_from_the_asset(self):
        self.db.save_cost_entry("A001", CostEntry("C1", "اول", "1405/06/16", 60000, useful_life=10))
        self.db.save_cost_entry("A001", CostEntry("C2", "دوم", "1405/07/15", 30000, useful_life=10))
        asset = self.db.get_asset("A001")
        asset.cost_entries = [entry for entry in asset.cost_entries if entry.entry_id == "C1"]
        self.db.update_asset(asset)
        self.assertEqual([entry.entry_id for entry in self.db.get_asset("A001").cost_entries], ["C1"])
        self.assertEqual(self.db.conn.execute(
            "SELECT count(*) FROM asset_costs WHERE asset_code='A001'").fetchone()[0], 1)

    def test_import_failure_rolls_back_assets_costs_and_history(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.upsert_many([example(asset_code="new"), example(asset_code="collision", tag_number="2/222222")], False)
        self.assertFalse(self.db.exists("new"))
        self.assertEqual(len(self.db.all_assets()), 1)

    def test_real_v1_database_migrates_without_changing_financial_data(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "v1.db"
            with closing(sqlite3.connect(path)) as conn:
                conn.execute(SCHEMA)
                conn.execute("PRAGMA user_version=1")
                conn.execute("INSERT INTO assets(asset_code,title,purchase_date,operation_date,cost,prior_depreciation,method,useful_life) VALUES ('2/222222','old','1402/01/01','1402/01/01',120000,24000,'SL',10)")
                conn.commit()
            with closing(DatabaseManager(path)) as db:
                asset = db.get_asset("2/222222")
                self.assertEqual((asset.cost, asset.prior_depreciation, asset.tag_number), (120000, 24000, "2/222222"))
                self.assertEqual(asset.asset_group, "unclassified")
                self.assertTrue(db.schema_backup_path.is_file())
                with closing(sqlite3.connect(db.schema_backup_path)) as old:
                    self.assertEqual(old.execute("PRAGMA user_version").fetchone()[0], 1)


class AssetTemplateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "template.xlsx"
        export_template(self.path, legacy=True)

    def tearDown(self):
        self.temp.cleanup()

    def fill(self):
        book = load_workbook(self.path)
        sheet = book["دارایی‌ها"]
        sheet.append([])
        values = [33, 3, 12, "۱۴۰۴/۰۱/۱۵", 120000, 360000, "نرم افزار", "2/222222", "205001", "101001", 1,
                  "A001", "اموال نامشهود", "نرم‌افزار", "حساب نرم افزار", "شخص", "شخص اول", "۱۴۰۴/۰۱/۲۰", "خط مستقیم", 0]
        for col, value in enumerate(values, 1):
            sheet.cell(2, col, value)
        cost = book["هزینه‌های تکمیلی"]
        for col, value in enumerate(["A001", "C01", "ارتقا", "۱۴۰۵/۰۶/۱۶", 120000, 0, 3, 33, 0, "خط مستقیم", 0], 1):
            cost.cell(2, col, value)
        book.save(self.path)
        book.close()

    def test_empty_template_keeps_original_columns_and_text_label(self):
        book = load_workbook(self.path)
        ws = book["دارایی‌ها"]
        self.assertEqual([ws.cell(1, c).value for c in range(1, 12)],
            ["نرخ استهلاک", "مدت سال استهلاک", "مدت به ماه", "تاریخ خرید", "ذخیره استهلاک", "قیمت خرید", "نام حساب کل", "شماره اموال", "کد حساب ذخیره", "حساب", "ردیف"])
        self.assertEqual(ws["H2"].number_format, "@")
        self.assertTrue(ws.sheet_view.rightToLeft)
        book.close()
        result = import_assets(self.path)
        self.assertFalse(result.assets)
        self.assertFalse(result.errors)

    def test_completed_template_imports_parent_cost_accounts_and_custody(self):
        self.fill()
        result = import_assets(self.path)
        self.assertFalse(result.errors, result.errors)
        asset = result.assets[0]
        self.assertEqual((asset.asset_code, asset.tag_number, asset.prior_months), ("A001", "2/222222", 12))
        self.assertEqual((asset.account_code, asset.reserve_account_code), ("101001", "205001"))
        self.assertEqual(asset.custodian, "شخص اول")
        self.assertEqual(asset.cost_entries[0].purchase_date, "1405/06/16")
        self.assertEqual(calculate(asset, 1405).depreciation, 140000)

    def test_incomplete_cost_and_short_date_are_reported(self):
        self.fill()
        book = load_workbook(self.path)
        book["هزینه‌های تکمیلی"]["A2"] = "missing"
        book["دارایی‌ها"]["D2"] = "404/1/15"
        book.save(self.path)
        book.close()
        result = import_assets(self.path)
        self.assertEqual(len(result.errors), 2)
        self.assertFalse(result.assets)

    def test_fractional_rate_is_consistent_for_costs(self):
        self.fill()
        book = load_workbook(self.path)
        book["هزینه‌های تکمیلی"]["H2"] = 0.33
        book["هزینه‌های تکمیلی"]["J2"] = "مانده نزولی"
        book.save(self.path)
        book.close()
        result = import_assets(self.path)
        self.assertFalse(result.errors)
        self.assertEqual(result.assets[0].cost_entries[0].rate, 33)
        self.assertEqual(calculate(result.assets[0], 1405).depreciation, 139800)


class AssetFormTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_land_needs_no_life_and_blank_label_can_be_saved(self):
        from ui.asset_dialogs import AssetDialog
        dialog = AssetDialog()
        dialog.asset_class.setCurrentIndex(dialog.asset_class.findData("immovable"))
        dialog.group.setCurrentIndex(dialog.group.findData("land"))
        dialog.title_edit.setText("زمین")
        dialog.purchase_edit.setText("۱۴۰۵/۰۱/۱۵")
        dialog.cost.setValue(120000)
        dialog.accept()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.assertFalse(dialog.asset.depreciable)
        self.assertEqual(dialog.asset.tag_number, "")
        dialog.close()

    def test_cost_dialog_retains_parent_and_independent_life(self):
        from ui.asset_dialogs import CostDialog
        dialog = CostDialog(None, example())
        dialog.title_edit.setText("تکمیل")
        dialog.purchase_edit.setText("۱۴۰۵/۰۶/۱۶")
        dialog.cost.setValue(60000)
        dialog.life.setValue(5)
        dialog.accept()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.assertEqual(dialog.entry.useful_life, 5)
        self.assertEqual(dialog.entry.purchase_date, "1405/06/16")
        dialog.close()

    def test_open_year_hides_assets_and_cost_layers_from_later_years(self):
        from ui.main_window import MainWindow
        from services.fiscal_service import FiscalService
        db = DatabaseManager(":memory:")
        db.add_asset(example(purchase_date="1405/01/15", prior_depreciation=0))
        db.add_asset(example(asset_code="FUT", purchase_date="1406/01/15", prior_depreciation=0))
        db.save_cost_entry("A001", CostEntry("C1", "هزینه آینده", "1406/06/16", 60000, useful_life=10))
        window = MainWindow(db)
        window.wait_for_data()
        self.assertEqual(window.matched_count, 1)
        rows = list(window.report_values("all"))
        self.assertEqual([row[0] for row in rows], ["A001"])
        self.assertEqual(rows[0][4], 120000)
        self.assertNotIn("سال آینده", rows[0][15] or "")
        window.close()
        self.assertEqual(FiscalService(db).close_year(1404)["asset_count"], 0)
        self.assertEqual(FiscalService(db).close_year(1405)["asset_count"], 1)
        db.close()

    def test_table_class_non_depreciable_filter_and_extended_report(self):
        from ui.main_window import MainWindow
        from ui.report_dialog import ReportDialog
        db = DatabaseManager(":memory:")
        db.add_asset(example(tag_number="2/222222", cost_entries=[
            CostEntry("C1", "تکمیل", "1405/06/16", 60000, useful_life=10)]))
        db.add_asset(example(asset_code="land", asset_group="land", prior_depreciation=0, useful_life=0))
        window = MainWindow(db)
        window.wait_for_data()
        window.class_filter.setCurrentIndex(window.class_filter.findData("immovable"))
        self.assertEqual(window.proxy.rowCount(), 2)
        window.method_filter.setCurrentIndex(window.method_filter.findData("NONE"))
        self.assertEqual(window.proxy.rowCount(), 1)
        self.assertEqual(window.proxy.index(0, 8).data(), "غیرمشمول استهلاک")
        window.method_filter.setCurrentIndex(0)
        window.search.setText("2/222222")
        dialog = ReportDialog(window)
        report = dialog.build_report()
        self.assertEqual(report.rows[0][4], 180000)
        self.assertEqual(report.rows[0][16], "2/222222")
        self.assertEqual(report.rows[0][18], "ساختمان و تأسیسات")
        dialog.close()
        window.close()
        db.close()
