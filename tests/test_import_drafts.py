"""Upload incomplete sheets, repair in-app, and preserve financial invariants."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from copy import deepcopy
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from openpyxl import Workbook
from PyQt6.QtWidgets import QApplication, QDialog

from core.depreciation import Asset
from database.db_manager import DatabaseManager, DATABASE_VERSION
from services import io_service as io
from services.import_drafts import ImportDraftService
from services.fiscal_service import FiscalService, FiscalError
from services.auth_service import AuthService
from services.backup_service import BackupService, BackupError
from services.restore_service import RestoreService


class DraftTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.path = self.root / 'input.xlsx'
        self.db = DatabaseManager(self.root / 'assets.db')
        self.service = ImportDraftService(self.db)

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    @staticmethod
    def row(account='001', date=None, tag=None):
        return [20, 5, 0, date, 0, 100000, 'رایانه', tag, '002', account, 1]

    def write(self, rows, headers=None):
        book = Workbook()
        book.active.title = 'دارایی‌ها'
        book.active.append(headers or io.ACCOUNTING_HEADERS)
        for row in rows:
            book.active.append(row)
        book.save(self.path)
        book.close()

    def upload(self, rows):
        self.write(rows)
        result = io.import_assets(self.path, existing_lookup=lambda account: io.find_accounting_asset(self.db, account))
        return result, self.service.upload(result)

    def first(self):
        return self.service.get(self.service.page()[0]['id'])

    @staticmethod
    def fix(record, account='001', date='1405/01/15'):
        payload = deepcopy(record['payload'])
        payload['fields'].update(account_code=account, purchase_date=date)
        return payload


class ImportDraftTests(DraftTestCase):
    def test_all_incomplete_rows_persist_after_restart_without_financial_assets(self):
        result, counts = self.upload([self.row(None), self.row('002')])
        self.assertEqual((counts['inserted'], counts['pending']), (0, 2))
        self.assertEqual(len(self.service.issues(result.source_digest)), 2)
        self.assertEqual(self.db.all_assets(), [])
        self.db.close()
        self.db = DatabaseManager(self.root / 'assets.db')
        self.service = ImportDraftService(self.db)
        self.assertEqual(self.service.count(), 2)
        self.assertEqual(self.first()['payload']['raw']['نام حساب كل'], 'رایانه')

    def test_mixed_upload_and_atomic_rollback_if_draft_storage_fails(self):
        self.write([self.row('good', '1405/01/15'), self.row('bad')])
        result = io.import_assets(self.path)
        with patch.object(self.service, '_stage', side_effect=sqlite3.OperationalError('disk failure')):
            with self.assertRaises(sqlite3.OperationalError):
                self.service.upload(result)
        self.assertEqual(self.db.all_assets(), [])
        counts = self.service.upload(result)
        self.assertEqual((counts['inserted'], counts['pending']), (1, 1))
        self.assertIsNotNone(self.db.get_asset('ACC:good'))

    def test_partial_save_reupload_dedup_and_completion_do_not_change_source(self):
        result, _ = self.upload([self.row(None)])
        original = self.path.read_bytes()
        record = self.first()
        partial = self.fix(record, date='تاریخ نامعتبر')
        self.service.save(record['id'], partial, expected_revision=0)
        self.assertEqual(self.service.upload(result)['created'], 0)
        saved = self.service.get(record['id'])
        self.assertEqual(saved['payload']['fields']['purchase_date'], 'تاریخ نامعتبر')
        with self.assertRaises(ValueError):
            self.service.save(record['id'], partial, expected_revision=0)
        fixed = self.fix(saved)
        self.service.complete(record['id'], fixed, expected_revision=1)
        self.assertEqual(self.service.count(), 0)
        self.assertIsNotNone(self.db.get_asset('ACC:001'))
        self.assertEqual(self.service.upload(result)['pending'], 0)
        self.assertEqual(self.service.count(status='resolved'), 1)
        with self.assertRaises(ValueError):
            self.service.complete(record['id'], fixed)
        self.assertEqual(len(self.db.all_assets()), 1)
        self.assertEqual(original, self.path.read_bytes())

    def test_duplicate_tag_stays_pending_until_corrected(self):
        self.db.add_asset(Asset('old', 'قدیمی', '1404/01/01', '', 50000, useful_life=5, tag_number='2/222'))
        _, counts = self.upload([self.row('001', '1405/01/15', '2/222')])
        self.assertEqual(counts['pending'], 1)
        record = self.first()
        with self.assertRaises(sqlite3.IntegrityError):
            self.service.complete(record['id'], record['payload'])
        self.assertEqual(self.service.get(record['id'])['status'], 'open')
        payload = deepcopy(record['payload'])
        payload['fields']['tag_number'] = '2/223'
        self.service.complete(record['id'], payload)
        self.assertEqual(self.db.get_asset('ACC:001').tag_number, '2/223')

    def test_existing_asset_requires_overwrite_and_closed_year_stays_frozen(self):
        self.upload([self.row('001', '1404/01/15')])
        FiscalService(self.db).close_year(1404)
        before = tuple(self.db.conn.execute('SELECT * FROM fiscal_assets').fetchone())
        self.upload([self.row('001')])
        record = self.first()
        payload = self.fix(record, date='1404/01/15')
        payload['fields']['cost'] = '200000'
        with self.assertRaises(ValueError):
            self.service.complete(record['id'], payload)
        with self.assertRaises(FiscalError):
            self.service.complete(record['id'], payload, overwrite=True)
        self.assertEqual(self.service.get(record['id'])['status'], 'open')
        self.assertEqual(self.db.get_asset('ACC:001').cost, 100000)
        self.assertEqual(tuple(self.db.conn.execute('SELECT * FROM fiscal_assets').fetchone()), before)

    def test_completion_and_status_are_one_transaction(self):
        self.upload([self.row()])
        record = self.first()
        with self.db.conn:
            self.db.conn.execute("CREATE TRIGGER fail_draft BEFORE UPDATE ON import_drafts BEGIN SELECT RAISE(ABORT,'failure'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.service.complete(record['id'], self.fix(record))
        self.assertIsNone(self.db.get_asset('ACC:001'))
        self.assertEqual(self.db.custody_history('ACC:001'), [])
        self.assertEqual(self.service.get(record['id'])['status'], 'open')

    def test_paging_archiving_and_search(self):
        self.upload([self.row(str(i)) for i in range(205)])
        self.assertEqual(len(self.service.page()), 100)
        self.assertEqual(len(self.service.page(offset=200)), 5)
        self.assertEqual(self.service.count(search='رایانه'), 205)
        self.assertEqual(self.service.count(search='۲۰۴'), 1)
        draft = self.first()
        self.service.archive(draft['id'])
        self.assertEqual(self.service.count(), 204)
        self.assertEqual(self.service.count(status='archived'), 1)
        self.service.archive(draft['id'], reopen=True)
        self.assertEqual(self.service.count(), 205)

    def test_missing_columns_can_be_added_during_repair(self):
        headers = [h for i, h in enumerate(io.ACCOUNTING_HEADERS) if i != 3]
        row = self.row()
        self.write([row[:3] + row[4:]], headers)
        self.service.upload(io.import_assets(self.path))
        record = self.first()
        self.service.complete(record['id'], self.fix(record))
        self.assertEqual(self.db.get_asset('ACC:001').purchase_date, '1405/01/15')

    def test_cost_of_failed_parent_is_retained_and_completed_after_parent(self):
        book = Workbook()
        book.active.title = 'دارایی‌ها'
        book.active.append(['شناسه ورود','شرح','تاریخ خرید','قیمت خرید','عمر مفید','شماره اموال'])
        book.active.append(['P1','مادر','1405/01/01',100000,5,'2/222'])
        sheet = book.create_sheet('هزینه‌های تکمیلی')
        sheet.append(list(io.COST_FIELDS.values()))
        sheet.append(['P1','C1','ارتقا','1405/02/16',50000,0,5,20,0,'SL',0])
        book.save(self.path)
        book.close()
        self.db.add_asset(Asset('old','قبلی','1405/01/01','',50000,useful_life=5,tag_number='2/222'))
        self.assertEqual(self.service.upload(io.import_assets(self.path))['pending'], 2)
        records = [self.service.get(row['id']) for row in self.service.page()]
        parent, cost = records
        with self.assertRaises(ValueError):
            self.service.complete(cost['id'], cost['payload'])
        payload = parent['payload']
        payload['fields']['tag_number'] = '2/223'
        self.service.complete(parent['id'], payload)
        self.service.complete(cost['id'], cost['payload'])
        self.assertEqual(self.db.get_asset('P1').cost_entries[0].cost, 50000)
        self.assertEqual(self.service.count(), 0)

    def test_backup_restore_keeps_partial_edits_and_validates_archive(self):
        self.upload([self.row()])
        record = self.first()
        payload = self.fix(record, date='ناتمام')
        self.service.save(record['id'], payload)
        auth = AuthService(self.db)
        auth.authenticate('admin','123456')
        auth.change_password('123456','Owner-test-password-2026')
        backup = BackupService(self.db,auth)
        path = backup.create_manual_backup(self.root / 'backup.db')
        self.service.archive(record['id'])
        RestoreService(backup).restore(path)
        self.assertEqual(self.service.count(), 1)
        self.assertEqual(self.first()['payload']['fields']['purchase_date'], 'ناتمام')
        auth.authenticate('admin','Owner-test-password-2026')
        conn = sqlite3.connect(path)
        with conn:
            conn.execute("UPDATE import_drafts SET payload_json='invalid'")
        conn.close()
        with self.assertRaises(BackupError):
            RestoreService(backup).inspect(path)
        self.assertEqual(self.service.count(), 1)

    def test_schema_three_migrates_with_safety_backup(self):
        self.db.close()
        conn = sqlite3.connect(self.root / 'assets.db')
        with conn:
            conn.execute('DROP TABLE import_drafts')
            conn.execute('PRAGMA user_version=3')
        conn.close()
        self.db = DatabaseManager(self.root / 'assets.db')
        self.assertEqual(self.db.conn.execute('PRAGMA user_version').fetchone()[0], DATABASE_VERSION)
        self.assertEqual(ImportDraftService(self.db).count(), 0)
        self.assertTrue(self.db.schema_backup_path.is_file())
        conn = sqlite3.connect(self.db.schema_backup_path)
        self.assertEqual(conn.execute('PRAGMA user_version').fetchone()[0], 3)
        conn.close()

    def test_signed_out_session_cannot_write(self):
        self.write([self.row()])
        auth = AuthService(self.db)
        service = ImportDraftService(self.db,auth)
        with self.assertRaises(ValueError):
            service.upload(io.import_assets(self.path))
        self.assertEqual(service.count(), 0)


class ImportDraftDialogTests(DraftTestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_editor_saves_incomplete_fields_and_completes_without_excel_changes(self):
        from ui.import_drafts_dialog import DraftEditorDialog, ImportDraftsDialog
        self.upload([self.row(None)])
        record = self.first()
        editor = DraftEditorDialog(self.service,record['id'])
        editor.edits['account_code'].setText('001')
        editor.save_temporary()
        editor.close()
        editor = DraftEditorDialog(self.service,record['id'])
        self.assertEqual(editor.edits['account_code'].text(), '۰۰۱')
        editor.edits['purchase_date'].setText('1405/01/15')
        editor.complete()
        self.assertEqual(editor.result(), QDialog.DialogCode.Accepted)
        self.assertIsNotNone(self.db.get_asset('ACC:001'))
        dialog = ImportDraftsDialog(self.service)
        self.assertEqual(dialog.table.rowCount(), 0)
        dialog.status.setCurrentIndex(dialog.status.findData('resolved'))
        self.assertEqual(dialog.table.rowCount(), 1)
        dialog.close()

    def test_main_window_uploads_entirely_incomplete_file(self):
        from ui.main_window import MainWindow
        from ui.import_issues_dialog import ImportIssuesDialog
        self.write([self.row(None)])
        window = MainWindow(self.db)
        window.wait_for_data()
        try:
            with patch('ui.main_window.QFileDialog.getOpenFileName', return_value=(str(self.path),'')), \
                 patch.object(ImportIssuesDialog,'exec',return_value=QDialog.DialogCode.Rejected), \
                 patch('ui.main_window.QMessageBox.critical') as critical:
                window.import_file()
                critical.assert_not_called()
            window.wait_for_data()
            self.assertEqual(self.service.count(), 1)
            self.assertEqual(self.db.all_assets(), [])
        finally:
            window.close()


if __name__ == '__main__':
    unittest.main()
