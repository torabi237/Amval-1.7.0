import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from PyQt6.QtWidgets import QApplication, QMessageBox
from PyQt6.QtCore import Qt
from core.depreciation import Asset, CostEntry
from database.db_manager import DatabaseManager, DATABASE_VERSION
from services.fiscal_service import (FiscalService,FiscalCalculator,FiscalError,period,
                                    calculation_details,validate_fiscal_archive)
from services.auth_service import AuthService
from services.backup_service import BackupService,BackupError
from services.restore_service import RestoreService


def sample():
    return Asset('A1','ساختمان','1403/01/01','1403/01/01',100000,
        prior_depreciation=20000,useful_life=5,asset_group='building',
        cost_entries=[CostEntry('C1','تکمیل','1404/01/01',20000,
                               prior_depreciation=4000,useful_life=5)])


class FiscalYearTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name)/'assets.db'
        self.db = DatabaseManager(self.path)
        self.db.add_asset(sample())
        self.service = FiscalService(self.db)

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def result(self, year):
        calc = FiscalCalculator(self.db.conn,year)
        if calc.closed:
            return next(calc.frozen_batches())[0][1]
        return next(calc.batch([self.db.get_asset('A1')]))[1]

    def close_through_1405(self):
        self.service.close_year(1404)
        self.service.close_year(1405)

    def test_imported_1404_and_sequential_carry_forward_with_new_policy(self):
        baseline = self.service.close_year(1404,username='admin')
        self.assertEqual((baseline['total_depreciation'],baseline['total_accumulated'],baseline['total_book_value']),
                         (0,24000,96000))
        values = next(FiscalCalculator(self.db.conn,1404).frozen_batches())[0][2]
        self.assertIsNone(values[12])  # The file has no annual expense for 1404.
        self.assertIsNone(values[11])
        first = self.service.close_year(1405)
        self.assertEqual((first['total_depreciation'],first['total_accumulated'],first['total_book_value']),
                         (24000,48000,72000))
        asset = self.db.get_asset('A1')
        asset.useful_life = 10
        self.db.update_asset(asset)
        next_result = self.result(1406)
        self.assertEqual((next_result.accumulated_start,next_result.depreciation,next_result.accumulated_end),
                         (48000,14000,62000))
        self.service.close_year(1406)
        self.assertEqual(self.result(1405).depreciation,24000)
        self.assertEqual(self.result(1406).book_value_end,58000)
        validate_fiscal_archive(self.db.conn)

    def test_closed_reports_do_not_use_changed_formulas_or_current_metadata(self):
        self.close_through_1405()
        original = list(FiscalCalculator(self.db.conn,1405).frozen_batches())[0]
        asset = self.db.get_asset('A1')
        asset.title = 'عنوان جدید'
        asset.tag_number = '2/222222'
        asset.method,asset.rate = 'DB',50
        self.db.update_asset(asset)
        self.db.add_asset(Asset('A2','جدید','1406/01/01','1406/01/01',5000,useful_life=5))
        with patch('services.fiscal_service._calculate_layer',side_effect=AssertionError('Historical recalculation')):
            frozen = list(FiscalCalculator(self.db.conn,1405).frozen_batches())[0]
        self.assertEqual(original,frozen)
        self.assertEqual(frozen[0][0].title,'ساختمان')
        self.assertEqual(len(frozen),1)

    def test_closed_capital_and_opening_reserve_cannot_be_edited_or_deleted(self):
        self.close_through_1405()
        for field,value in [('cost',110000),('prior_depreciation',10000),('salvage',1),
                            ('purchase_date','1403/02/01'),('prior_months',1),('asset_group','land')]:
            with self.subTest(field=field):
                asset = self.db.get_asset('A1')
                setattr(asset,field,value)
                with self.assertRaises(ValueError):
                    self.db.update_asset(asset)
        with self.assertRaises(FiscalError):
            self.db.delete_assets(['A1'])
        with self.assertRaises(FiscalError):
            self.db.delete_cost_entry('A1','C1')
        entry = self.db.get_asset('A1').cost_entries[0]
        entry.prior_depreciation = 0
        with self.assertRaises(FiscalError):
            self.db.save_cost_entry('A1',entry)
        with self.assertRaises(FiscalError):
            self.db.add_asset(Asset('backdated','قدیمی','1405/01/01','1405/01/01',1000,useful_life=5))
        self.assertEqual(self.db.get_asset('A1').cost,100000)
        self.assertEqual(self.db.get_asset('A1').cost_entries[0].prior_depreciation,4000)

    def test_new_expenses_have_independent_dates_and_balances(self):
        self.close_through_1405()
        self.db.save_cost_entry('A1',CostEntry('C2','ارتقا','1406/07/16',60000,useful_life=5))
        result = self.result(1406)
        self.assertEqual((result.accumulated_start,result.depreciation,result.book_value_end),(48000,29000,103000))
        self.service.close_year(1406)
        details = {key:r for key,_,r in calculation_details(self.db.conn,self.db.get_asset('A1'),1406)}
        self.assertEqual((details['cost:C2'].months_active,details['cost:C2'].depreciation),(5,5000))

    def test_last_half_of_esfand_carries_undepr_cost_to_next_year(self):
        self.service.close_year(1404)
        self.db.save_cost_entry('A1',CostEntry('C2','هزینه پایان سال','1405/12/16',60000,useful_life=5))
        self.service.close_year(1405)
        self.assertEqual(self.result(1405).depreciation,24000)
        self.assertEqual(self.result(1406).depreciation,36000)
        self.assertEqual(self.result(1406).accumulated_start,48000)

    def test_close_is_ordered_and_cancellation_rolls_back_all_rows_and_log(self):
        with self.assertRaises(FiscalError):
            self.service.close_year(1405)
        self.service.close_year(1404)
        def cancel(done,total):
            if done:
                raise InterruptedError('cancel')
        with self.assertRaises(InterruptedError):
            self.service.close_year(1405,progress=cancel)
        self.assertIsNone(period(self.db.conn,1405))
        self.assertEqual(self.db.conn.execute('SELECT COUNT(*) FROM fiscal_assets WHERE fiscal_year=1405').fetchone()[0],0)
        self.assertEqual(self.db.conn.execute('SELECT COUNT(*) FROM fiscal_layers WHERE fiscal_year=1405').fetchone()[0],0)
        self.assertEqual(self.db.conn.execute("SELECT COUNT(*) FROM activity_log WHERE event='fiscal_close'").fetchone()[0],1)
        self.service.close_year(1405)
        with self.assertRaises(FiscalError):
            self.service.close_year(1405)
        with self.assertRaises(FiscalError):
            self.service.close_year(1407)

    def test_import_is_atomic_when_one_row_changes_a_closed_balance(self):
        self.close_through_1405()
        valid = Asset('A2','جدید','1406/01/01','1406/01/01',1000,useful_life=5)
        invalid = self.db.get_asset('A1')
        invalid.prior_depreciation = 0
        with self.assertRaises(FiscalError):
            self.db.upsert_many([valid,invalid],True)
        self.assertIsNone(self.db.get_asset('A2'))
        self.assertEqual(self.db.get_asset('A1').prior_depreciation,20000)

    def test_future_costs_and_assets_are_not_part_of_1404_or_1405_archive(self):
        self.db.save_cost_entry('A1',CostEntry('future','ارتقا','1406/01/01',60000,useful_life=5))
        self.db.add_asset(Asset('A2','جدید','1406/01/01','1406/01/01',1000,useful_life=5))
        self.close_through_1405()
        for year in (1404,1405):
            frozen = next(FiscalCalculator(self.db.conn,year).frozen_batches())
            self.assertEqual(len(frozen),1)
            self.assertEqual(len(frozen[0][0].cost_entries),1)
            self.assertEqual(frozen[0][1].cost_total,120000)
        self.assertEqual(self.result(1406).depreciation,36000)

    def test_backup_restore_preserves_closed_facts_and_rejects_missing_archive(self):
        self.close_through_1405()
        backup = BackupService(self.db,directory=Path(self.temp.name)/'backups')
        saved = backup.create_manual_backup(Path(self.temp.name)/'closed.db')
        original = list(FiscalCalculator(self.db.conn,1405).frozen_batches())[0]
        self.service.close_year(1406)
        RestoreService(backup).restore(saved)
        self.assertIsNone(period(self.db.conn,1406))
        self.assertEqual(list(FiscalCalculator(self.db.conn,1405).frozen_batches())[0],original)
        with closing(sqlite3.connect(saved)) as conn:
            conn.execute('DROP TABLE fiscal_layers')
            conn.commit()
        with self.assertRaises(BackupError):
            RestoreService(backup).inspect(saved)

    def test_corrupt_snapshot_is_detected_without_recalculation(self):
        self.close_through_1405()
        with self.db.conn:
            self.db.conn.execute("DELETE FROM fiscal_layers WHERE fiscal_year=1405 AND layer_key='cost:C1'")
        with self.assertRaises(FiscalError):
            validate_fiscal_archive(self.db.conn)

    def test_only_authenticated_admin_can_close_year(self):
        auth = AuthService(self.db)
        with self.assertRaises(FiscalError):
            FiscalService(self.db,auth).close_year(1404)
        auth.authenticate('admin','123456')
        with self.assertRaises(FiscalError):
            FiscalService(self.db,auth).close_year(1404)
        auth.change_password('123456','Fiscal-test-password-2026')
        closed = FiscalService(self.db,auth).close_year(1404)
        self.assertEqual(closed['closed_by'],'admin')

    def test_v2_migration_preserves_rows_and_does_not_close_incomplete_import(self):
        self.db.close()
        with closing(sqlite3.connect(self.path)) as conn:
            for table in ('fiscal_layers','fiscal_assets','fiscal_periods'):
                conn.execute('DROP TABLE '+table)
            conn.execute('PRAGMA user_version=2')
            conn.commit()
        self.db = DatabaseManager(self.path)
        self.assertEqual(self.db.get_asset('A1').prior_depreciation,20000)
        self.assertEqual(self.db.conn.execute('PRAGMA user_version').fetchone()[0],DATABASE_VERSION)
        self.assertEqual(FiscalService(self.db).periods(),[])
        with closing(sqlite3.connect(self.db.schema_backup_path)) as backup:
            self.assertEqual(backup.execute('PRAGMA user_version').fetchone()[0],2)

    def test_zero_opening_for_an_organization_with_only_new_assets(self):
        self.db.delete_assets(['A1'])
        self.db.add_asset(Asset('new','جدید','1405/01/15','1405/01/15',120000,useful_life=5))
        self.assertEqual(self.service.close_year(1404)['asset_count'],0)
        self.assertEqual(self.service.close_year(1405)['total_depreciation'],24000)
        validate_fiscal_archive(self.db.conn)


class FiscalUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = DatabaseManager(Path(self.temp.name)/'assets.db')
        self.db.add_asset(sample())
        self.service = FiscalService(self.db)
        self.service.close_year(1404)
        self.service.close_year(1405)
        from ui.main_window import MainWindow
        self.window = MainWindow(self.db)
        self.window.year.setValue(1405)
        self.window.wait_for_data()

    def tearDown(self):
        self.window.close()
        self.db.close()
        self.temp.cleanup()

    def test_closed_paging_details_and_reports_ignore_changed_live_data(self):
        from ui.report_dialog import ReportDialog
        from ui.asset_dialogs import AssetDetailsDialog
        original = list(self.window.report_values('all'))
        asset = self.db.get_asset('A1')
        asset.useful_life = 10
        asset.title = 'عنوان جدید'
        self.db.update_asset(asset)
        with patch('services.fiscal_service._calculate_layer',side_effect=AssertionError('Recalculation')):
            self.window.refresh()
            self.window.wait_for_data()
            self.assertEqual(list(self.window.report_values('all')),original)
            dialog = ReportDialog(self.window)
            self.assertIn('سال بسته‌شده',dialog.build_report().context)
            self.assertEqual(dialog.build_report().rows[0][12],24000)
            dialog.close()
            details = AssetDetailsDialog(self.window,'A1')
            self.assertTrue(details.readonly)
            self.assertEqual(details.cost_table.rowCount(),2)
            details.close()
        self.window.year.setValue(1406)
        self.window.wait_for_data()
        self.assertEqual(self.window.model.rows[0][1].accumulated_start,48000)
        self.assertEqual(self.window.model.rows[0][1].depreciation,14000)

    def test_1404_report_does_not_invent_annual_depreciation(self):
        from ui.report_dialog import ReportDialog
        self.window.year.setValue(1404)
        self.window.wait_for_data()
        dialog = ReportDialog(self.window)
        report = dialog.build_report()
        self.assertIsNone(report.rows[0][12])
        self.assertIsNone(report.totals()[12])
        self.assertEqual(report.rows[0][13],24000)
        self.assertIn('جزئیات استهلاک سال ۱۴۰۴',report.context)
        dialog.close()

    def test_year_closing_ui_worker_creates_backup_and_transfers_balance(self):
        from ui.fiscal_dialog import FiscalDialog
        from time import monotonic
        self.window.backup_service = BackupService(self.db,directory=Path(self.temp.name)/'backups')
        dialog = FiscalDialog(self.window)
        self.assertEqual(dialog.next_year,1406)
        with patch('ui.fiscal_dialog.QMessageBox.question',return_value=QMessageBox.StandardButton.Yes):
            dialog.close_year()
        deadline = monotonic()+15
        while dialog.job and monotonic()<deadline:
            self.app.processEvents()
            if dialog.job:
                dialog.job.wait(10)
        self.assertIsNone(dialog.job)
        self.assertTrue(dialog.changed)
        self.assertTrue(dialog.backup_path.is_file())
        self.assertEqual(period(self.db.conn,1406)['total_accumulated'],72000)
        dialog.close()
        self.window.wait_for_data()

    def test_closed_reports_include_all_pages_and_export_without_recalculation(self):
        from ui.report_dialog import ReportDialog
        from services.report_service import export_excel
        from openpyxl import load_workbook
        self.db.upsert_many([Asset(f'S{i:04}','دارایی','1406/01/15','1406/01/15',i*1000,useful_life=5)
                             for i in range(1,325)],False)
        self.service.close_year(1406)
        with patch('services.fiscal_service._calculate_layer',side_effect=AssertionError('Recalculation')):
            self.window.year.setValue(1406)
            self.window.wait_for_data()
            self.assertEqual(self.window.matched_count,325)
            self.assertEqual(self.window.page_count,4)
            self.window.table.sortByColumn(0,Qt.SortOrder.AscendingOrder)
            self.window.go_page(3)
            self.assertEqual(self.window.model.rowCount(),25)
            dialog = ReportDialog(self.window)
            self.assertEqual(len(dialog.report.rows),200)
            report = dialog.build_report()
            self.assertEqual(len(report.rows),325)
            self.assertFalse(dialog.exclude_fully_depreciated.isChecked())
            target = Path(self.temp.name)/'closed-1406.xlsx'
            export_excel(target,report)
            book = load_workbook(target)
            self.assertEqual(book.active.cell(329,1).value,'S۰۳۲۴')
            book.close()
            dialog.close()


if __name__=='__main__':
    unittest.main()
