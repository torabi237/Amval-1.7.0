"""Accounting export identity, preservation and fiscal safety regressions."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from dataclasses import replace
from pathlib import Path
import tempfile
import unittest
import sqlite3
from unittest.mock import patch

from openpyxl import load_workbook
from PyQt6.QtWidgets import QApplication, QDialog

from core.depreciation import Asset, CostEntry, METHOD_DB, METHOD_SL
from database.db_manager import DatabaseManager
from services.io_service import (ACCOUNTING_HEADERS, ImportFormatError, accounting_preview,
                                export_template, import_assets, find_accounting_asset, export_import_errors)
from services.fiscal_service import FiscalService, FiscalError


class AccountingImportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / 'input.xlsx'
        export_template(self.path)
        self.db = DatabaseManager(':memory:')

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def write(self, rows):
        book = load_workbook(self.path)
        sheet = book.active
        for index, values in enumerate(rows, 2):
            for col, value in enumerate(values, 1):
                sheet.cell(index, col, value)
        book.save(self.path)
        book.close()

    def row(self, account='00101001', title='رایانه', tag=None, order=1):
        return [20, 5, 12, '۱۴۰۴/۰۱/۱۵', 20000, 100000, title, tag, '00205001', account, order]

    def lookup(self, account):
        return find_accounting_asset(self.db, account)

    def test_template_is_blank_single_sheet_and_exact_accounting_headers(self):
        book = load_workbook(self.path)
        self.assertEqual(book.sheetnames, ['دارایی‌ها'])
        sheet = book.active
        self.assertEqual(sheet.max_column, 11)
        self.assertEqual([c.value for c in sheet[1]], ACCOUNTING_HEADERS)
        self.assertFalse(any(c.value is not None for row in sheet.iter_rows(min_row=2) for c in row))
        for letter in ('D', 'H', 'I', 'J'):
            self.assertEqual(sheet[f'{letter}2'].number_format, '@')
        book.close()
        self.assertEqual(import_assets(self.path).errors, [])

    def test_stable_identity_survives_reordering_rename_and_tag_changes(self):
        self.write([self.row(), self.row('00101002', order=2)])
        first = import_assets(self.path)
        self.assertFalse(first.errors)
        self.assertEqual(self.db.upsert_many(first.assets, False), (2, 0, 0))
        self.write([self.row('00101002', 'شرح اصلاح‌شده', '2/222222', 99), self.row(order=88)])
        second = import_assets(self.path, existing_lookup=self.lookup)
        self.assertFalse(second.errors)
        self.assertEqual(second.assets[0].asset_code, 'ACC:00101002')
        self.assertEqual(self.db.upsert_many(second.assets, False), (0, 0, 2))
        self.assertEqual(self.db.upsert_many(second.assets, True), (0, 2, 0))
        self.assertEqual(self.db.get_asset('ACC:00101002').tag_number, '2/222222')

    def test_existing_manual_identity_custody_group_method_salvage_and_costs_preserved(self):
        existing = Asset('manual-A1', 'قدیمی', '1404/01/15', '1404/02/01', 100000,
            salvage=1000, prior_depreciation=20000, useful_life=5, method=METHOD_DB, rate=20,
            account_code='00101001', account_name='حساب اداری', tag_number='2/123456', asset_group='office',
            custody_kind='person', custodian='شخص اول', custody_date='1404/03/01',
            cost_entries=[CostEntry('C1', 'ارتقا', '1405/01/15', 10000, useful_life=5)])
        self.db.add_asset(existing)
        self.write([self.row()])
        result = import_assets(self.path, existing_lookup=self.lookup)
        self.assertFalse(result.errors)
        asset = result.assets[0]
        self.assertEqual(asset.asset_code, 'manual-A1')
        for field in ('operation_date', 'salvage', 'method', 'tag_number', 'asset_group',
                      'account_name', 'custody_kind', 'custodian', 'custody_date', 'cost_entries'):
            self.assertEqual(getattr(asset, field), getattr(existing, field), field)
        self.db.upsert_many(result.assets, True)
        self.assertEqual(len(self.db.custody_history('manual-A1')), 1)
        self.assertEqual(len(self.db.get_asset('manual-A1').cost_entries), 1)

    def test_classification_supports_land_rights_and_declining_method(self):
        land = [None, None, 0, '1404/01/15', 0, 100000, 'زمین', None, None, '101', 1]
        rights = [None, None, 0, '1404/01/15', 0, 20000, 'امتیاز برق', None, None, '102', 2]
        self.write([land, rights, self.row('103')])
        result = import_assets(self.path, accounting_choices={
            '101': {'group': 'land'}, '102': {'group': 'rights'},
            '103': {'group': 'office', 'method': METHOD_DB}})
        self.assertFalse(result.errors)
        self.assertFalse(result.assets[0].depreciable)
        self.assertFalse(result.assets[1].depreciable)
        self.assertEqual(result.assets[2].method, METHOD_DB)

    def test_blank_duplicate_accounts_and_incomplete_dates_are_reported(self):
        self.write([self.row(None), self.row('۱۰۱'), self.row(101)])
        result = import_assets(self.path)
        self.assertEqual(len(result.errors), 2)
        self.assertIn('سطر 2', result.errors[0])
        self.assertIn('تکراری', result.errors[1])
        self.assertEqual(len(accounting_preview(self.path)), 1)
        row = self.row()
        row[3] = '404/1/15'
        self.write([row])
        result = import_assets(self.path)
        self.assertTrue(any('سطر 2' in error for error in result.errors))

    def test_closed_history_blocks_financial_change_and_rolls_back_batch(self):
        self.write([self.row()])
        self.db.upsert_many(import_assets(self.path).assets, False)
        FiscalService(self.db).close_year(1404)
        changed = self.row()
        changed[5] = 110000
        new = self.row('new')
        new[3], new[4] = '1405/01/15', 0
        self.write([new, changed])
        result = import_assets(self.path, existing_lookup=self.lookup)
        self.assertFalse(result.errors)
        with self.assertRaises(FiscalError):
            self.db.upsert_many(result.assets, True)
        self.assertIsNone(self.db.get_asset('ACC:new'))
        self.assertEqual(self.db.get_asset('ACC:00101001').cost, 100000)

    def test_preview_uses_existing_asset_and_supports_old_templates(self):
        self.write([self.row()])
        self.db.upsert_many(import_assets(self.path).assets, False)
        preview = accounting_preview(self.path, self.lookup)
        self.assertEqual(preview[0]['existing'].asset_code, 'ACC:00101001')
        export_template(self.path, legacy=True)
        self.assertIsNone(accounting_preview(self.path))
        self.assertFalse(import_assets(self.path).errors)

    def test_ambiguous_existing_accounts_and_reserved_identity_collision_are_rejected(self):
        asset = Asset('manual1', 'دارایی', '1404/01/15', '1404/01/15', 100000,
                      useful_life=5, account_code='101')
        self.db.add_asset(asset)
        self.db.add_asset(replace(asset, asset_code='manual2'))
        with self.assertRaisesRegex(ImportFormatError, 'چند دارایی'):
            self.lookup('101')
        self.db.add_asset(replace(asset, asset_code='ACC:102', account_code='103'))
        with self.assertRaisesRegex(ImportFormatError, 'تعارض'):
            self.lookup('102')

    def test_partial_rows_keep_excel_numbers_and_optional_blanks_do_not_block(self):
        missing = self.row('bad')
        missing[3], missing[5] = None, None
        self.write([self.row(), [None] * 11, missing, self.row('002')])
        result = import_assets(self.path)
        self.assertEqual(result.total_rows, 3)
        self.assertEqual(len(result.assets), 2)
        self.assertEqual(len(result.errors), 1)
        self.assertIn('سطر 4', result.errors[0])
        self.assertIn('تاریخ خرید', result.errors[0])
        self.assertIn('قیمت خرید', result.errors[0])
        self.assertEqual(result.asset_rows, {'ACC:00101001': 2, 'ACC:002': 5})
        self.assertEqual(self.db.upsert_valid_many(result.assets, False), (2, 0, 0, []))

    def test_missing_entire_required_column_returns_row_errors(self):
        self.write([self.row(), self.row('002')])
        book = load_workbook(self.path)
        book.active.delete_cols(6)
        book.save(self.path)
        book.close()
        result = import_assets(self.path)
        self.assertEqual(len(result.errors), 2)
        self.assertFalse(result.assets)
        self.assertIn('سطر 2', result.errors[0])
        self.assertIn('سطر 3', result.errors[1])

    def test_invalid_row_does_not_reserve_identity_of_later_valid_row(self):
        invalid = self.row()
        invalid[3] = None
        self.write([invalid, self.row()])
        result = import_assets(self.path)
        self.assertEqual(len(result.assets), 1)
        self.assertEqual(len(result.errors), 1)
        self.assertEqual(result.asset_rows['ACC:00101001'], 3)

    def test_ambiguous_match_isolated_to_its_row(self):
        asset = Asset('manual1', 'دارایی', '1404/01/15', '1404/01/15', 100000,
                      useful_life=5, account_code='101')
        self.db.add_asset(asset)
        self.db.add_asset(replace(asset, asset_code='manual2'))
        self.write([self.row('101'), self.row('102')])
        self.assertEqual(len(accounting_preview(self.path, self.lookup)), 1)
        result = import_assets(self.path, existing_lookup=self.lookup)
        self.assertEqual(len(result.assets), 1)
        self.assertEqual(len(result.errors), 1)
        self.assertIn('سطر 2', result.errors[0])

    def test_partial_database_write_preserves_closed_year_and_skips_duplicate_tag(self):
        self.write([self.row(tag='2/123456')])
        self.db.upsert_many(import_assets(self.path).assets, False)
        FiscalService(self.db).close_year(1404)
        changed = self.row(tag='2/123456')
        changed[5] = 110000
        duplicate = self.row('duplicate', tag='2/123456')
        valid = self.row('valid')
        duplicate[3], duplicate[4] = '1405/01/15', 0
        valid[3], valid[4] = '1405/01/15', 0
        self.write([changed, duplicate, valid])
        result = import_assets(self.path, existing_lookup=self.lookup)
        self.assertEqual(len(result.assets), 2)  # Duplicate tag within this file is a row error.
        self.assertEqual(len(result.errors), 1)
        ins, upd, skip, failures = self.db.upsert_valid_many(result.assets, True)
        self.assertEqual((ins, upd, skip), (1, 0, 0))
        self.assertEqual(len(failures), 1)
        self.assertEqual(self.db.get_asset('ACC:00101001').cost, 100000)
        self.assertIsNotNone(self.db.get_asset('ACC:valid'))
        # An existing tag collision not duplicated within the file is isolated too.
        self.write([duplicate])
        result = import_assets(self.path)
        self.assertEqual(len(self.db.upsert_valid_many(result.assets, False)[3]), 1)
        self.assertIsNone(self.db.get_asset('ACC:duplicate'))

    def test_savepoint_rolls_back_all_parts_of_failed_row_and_io_failure_rolls_back_batch(self):
        self.write([self.row('bad'), self.row('good')])
        assets = import_assets(self.path).assets
        original = self.db._save_costs
        def fail_one(asset):
            original(asset)
            if asset.asset_code == 'ACC:bad':
                raise ValueError('ردیف نامعتبر آزمایشی')
        with patch.object(self.db, '_save_costs', side_effect=fail_one):
            ins, _, _, failures = self.db.upsert_valid_many(assets, False)
        self.assertEqual(ins, 1)
        self.assertEqual(len(failures), 1)
        self.assertIsNone(self.db.get_asset('ACC:bad'))
        self.assertEqual(self.db.custody_history('ACC:bad'), [])
        self.assertIsNotNone(self.db.get_asset('ACC:good'))
        self.db.delete_assets(['ACC:good'])
        def io_failure(asset):
            original(asset)
            if asset.asset_code == 'ACC:good':
                raise sqlite3.OperationalError('disk failure')
        with patch.object(self.db, '_save_costs', side_effect=io_failure):
            with self.assertRaises(sqlite3.OperationalError):
                self.db.upsert_valid_many(assets, False)
        self.assertIsNone(self.db.get_asset('ACC:bad'))
        self.assertIsNone(self.db.get_asset('ACC:good'))
        self.assertEqual(self.db.custody_history('ACC:bad'), [])

    def test_issue_export_keeps_all_rows(self):
        path = Path(self.temp.name) / 'issues.xlsx'
        messages = [f'سطر {i}: تاریخ خرید خالی است.' for i in range(2, 207)]
        export_import_errors(path, messages)
        book = load_workbook(path)
        self.assertEqual(book.active.max_row, 206)
        self.assertIn('۲۰۶', book.active['A206'].value)
        book.close()


class AccountingDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_group_choices_bulk_filter_and_method_enablement(self):
        from ui.accounting_import_dialog import AccountingImportDialog
        rows = [{'account': str(i), 'title': f'دارایی {i}', 'rate': '20', 'life': '5', 'existing': None}
                for i in range(3)]
        dialog = AccountingImportDialog(rows)
        dialog.table.selectAll()
        dialog.bulk_group.setCurrentIndex(dialog.bulk_group.findData('land'))
        dialog.apply_group()
        self.assertTrue(all(v['group'] == 'land' for v in dialog.choices().values()))
        self.assertFalse(dialog.table.cellWidget(0, 5).isEnabled())
        dialog.search.setText('1')
        dialog.bulk_group.setCurrentIndex(dialog.bulk_group.findData('office'))
        dialog.apply_group()
        self.assertEqual(dialog.choices()['1']['group'], 'office')
        self.assertEqual(dialog.choices()['0']['group'], 'land')
        self.assertTrue(dialog.table.cellWidget(1, 5).isEnabled())
        dialog.bulk_method.setCurrentIndex(dialog.bulk_method.findData(METHOD_DB))
        dialog.apply_method()
        self.assertEqual(dialog.choices()['1']['method'], METHOD_DB)
        dialog.close()

    def test_main_window_cancellation_and_confirmed_import(self):
        from ui.main_window import MainWindow
        from ui.accounting_import_dialog import AccountingImportDialog
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'input.xlsx'
            export_template(path)
            book = load_workbook(path)
            for col, value in enumerate([None, None, 0, '1404/01/15', 0, 100000,
                                         'زمین', None, None, '00101', 1], 1):
                book.active.cell(2, col, value)
            book.save(path)
            book.close()
            db = DatabaseManager(':memory:')
            window = MainWindow(db)
            window.wait_for_data()
            try:
                with patch('ui.main_window.QFileDialog.getOpenFileName', return_value=(str(path), '')):
                    with patch.object(AccountingImportDialog, 'exec', return_value=QDialog.DialogCode.Rejected):
                        window.import_file()
                    self.assertIsNone(db.get_asset('ACC:00101'))
                    with patch.object(AccountingImportDialog, 'exec', return_value=QDialog.DialogCode.Accepted), \
                         patch.object(AccountingImportDialog, 'choices', return_value={'00101': {'group': 'land', 'method': METHOD_SL}}), \
                         patch('ui.main_window.QMessageBox.exec'), \
                         patch('ui.main_window.QMessageBox.critical') as critical:
                        window.import_file()
                        critical.assert_not_called()
                    window.wait_for_data()
                    asset = db.get_asset('ACC:00101')
                    self.assertIsNotNone(asset)
                    self.assertEqual(asset.account_code, '00101')
                    self.assertFalse(asset.depreciable)
            finally:
                window.close()
                db.close()

    def test_main_window_imports_healthy_rows_and_displays_full_issue_list(self):
        from ui.main_window import MainWindow
        from ui.accounting_import_dialog import AccountingImportDialog
        from ui.import_issues_dialog import ImportIssuesDialog
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'input.xlsx'
            export_template(path)
            book = load_workbook(path)
            sheet = book.active
            good = [20, 5, 0, '1404/01/15', 0, 100000, 'رایانه', None, None, '00101', 1]
            bad = [20, 5, 0, None, 0, 100000, 'رایانه', None, None, None, 2]
            for row, values in enumerate((good, bad), 2):
                for col, value in enumerate(values, 1):
                    sheet.cell(row, col, value)
            book.save(path)
            book.close()
            db = DatabaseManager(':memory:')
            window = MainWindow(db)
            window.wait_for_data()
            captured = []
            def show_issues(dialog):
                captured.extend(dialog.errors)
                return QDialog.DialogCode.Rejected
            try:
                with patch('ui.main_window.QFileDialog.getOpenFileName', return_value=(str(path), '')), \
                     patch.object(AccountingImportDialog, 'exec', return_value=QDialog.DialogCode.Accepted), \
                     patch.object(ImportIssuesDialog, 'exec', new=show_issues), \
                     patch('ui.main_window.QMessageBox.critical') as critical:
                    window.import_file()
                    critical.assert_not_called()
                window.wait_for_data()
                self.assertIsNotNone(db.get_asset('ACC:00101'))
                self.assertEqual(len(captured), 1)
                self.assertIn('سطر 3', captured[0])
                # The original incomplete row remains untouched in the source file.
                self.assertEqual(load_workbook(path).active['D3'].value, None)
            finally:
                window.close()
                db.close()

    def test_issue_dialog_does_not_truncate_after_100_items(self):
        from ui.import_issues_dialog import ImportIssuesDialog
        messages = [f'سطر {i}: تاریخ خرید خالی است.' for i in range(2, 207)]
        dialog = ImportIssuesDialog('گزارش آزمون', messages)
        self.assertEqual(len(dialog.details.toPlainText().splitlines()), 205)
        self.assertIn('۲۰۶', dialog.details.toPlainText())
        dialog.close()


if __name__ == '__main__':
    unittest.main()
