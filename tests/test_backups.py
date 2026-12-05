"""بررسی بک‌آپ کامل، WAL، مسیر محافظت‌شده و خروج برنامه با فایل‌های مستقل."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PyQt6.QtWidgets import QApplication, QDialog

from core.depreciation import Asset
from database.db_manager import DatabaseManager
from services.auth_service import AuthService
from services.backup_service import BackupError, BackupService
from services.organization import Organization
from ui.backup_dialog import BackupDialog
from ui.main_window import MainWindow
from ui.session_controller import SessionController
from ui.theme import apply_theme


class BackupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        apply_theme(cls.app)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db = DatabaseManager(self.root / "assets.db")
        self.db.add_asset(Asset("001", "رایانه", "1402/01/01", "1402/01/01", 120000, useful_life=5))
        self.db.save_organization(Organization(name="سازمان نمونه", logo=b"sample-logo"))
        self.service = BackupService(self.db)

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def test_full_live_wal_backup_preserves_all_tables_and_snapshot(self):
        AuthService(self.db)
        self.db.conn.execute("PRAGMA journal_mode=WAL")
        self.db.conn.execute("PRAGMA wal_autocheckpoint=0")
        self.db.add_asset(Asset("002", "خودرو", "1402/01/01", "1402/01/01", 980000, useful_life=5))
        self.assertTrue(Path(str(self.db.path) + "-wal").exists())
        destination = self.root / "نسخه دستی.db"
        saved = self.service.create_manual_backup(destination)
        self.assertEqual(saved, destination.resolve())
        with closing(sqlite3.connect(saved)) as backup:
            self.assertEqual(backup.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
            self.assertEqual(backup.execute("PRAGMA journal_mode").fetchone()[0], "delete")
            self.assertEqual(backup.execute("SELECT COUNT(*) FROM assets").fetchone()[0], 2)
            self.assertEqual(backup.execute("SELECT name, logo FROM organization").fetchone(), ("سازمان نمونه", b"sample-logo"))
            stored_hash = backup.execute("SELECT password_hash FROM users WHERE username='admin'").fetchone()[0]
            self.assertTrue(stored_hash.startswith("pbkdf2_sha256$"))
            self.assertIn("backup_settings", {row[0] for row in backup.execute("SELECT name FROM sqlite_master WHERE type='table'")})
        self.db.delete_assets(["002"])
        with closing(sqlite3.connect(saved)) as backup:
            self.assertEqual(backup.execute("SELECT COUNT(*) FROM assets").fetchone()[0], 2)

    def test_auto_unique_names_and_persisted_directory(self):
        folder = self.root / "محل بک‌آپ"
        folder.mkdir()
        self.service.set_auto_directory(folder)
        recreated = BackupService(self.db)
        self.assertEqual(recreated.auto_directory, folder.resolve())
        first = recreated.create_auto_backup()
        second = recreated.create_auto_backup()
        self.assertNotEqual(first, second)
        self.assertTrue(first.exists() and second.exists())
        self.assertEqual(len(recreated.recent_auto_backups()), 2)
        with closing(sqlite3.connect(second)) as backup:
            self.assertEqual(backup.execute("SELECT value FROM backup_settings WHERE key='auto_directory'").fetchone()[0], str(folder.resolve()))

    def test_original_database_and_sidecars_cannot_be_destinations(self):
        for destination in (self.db.path, self.db.path + "-wal", self.db.path + "-shm", self.db.path + "-journal"):
            with self.assertRaises(BackupError):
                self.service.create_manual_backup(destination)
        alias = self.root / "source_alias.db"
        os.link(self.db.path, alias)
        with self.assertRaises(BackupError):
            self.service.create_manual_backup(alias)
        self.assertEqual(self.db.get_asset("001").cost, 120000)

    def test_failure_preserves_old_destination_and_removes_temp_file(self):
        destination = self.root / "existing.db"
        destination.write_bytes(b"previous backup contents")
        with patch("services.backup_service.os.replace", side_effect=PermissionError("destination locked")):
            with self.assertRaises(BackupError):
                self.service.create_manual_backup(destination)
        self.assertEqual(destination.read_bytes(), b"previous backup contents")
        self.assertEqual(list(self.root.glob(".backup_*.tmp*")), [])

    def test_active_transaction_is_not_committed_by_backup(self):
        self.db.conn.execute("UPDATE assets SET title='pending' WHERE asset_code='001'")
        with self.assertRaises(BackupError):
            self.service.create_manual_backup(self.root / "pending.db")
        self.assertTrue(self.db.conn.in_transaction)
        self.db.conn.rollback()
        self.assertEqual(self.db.get_asset("001").title, "رایانه")

    def test_manual_role_check_and_automatic_after_logout(self):
        auth = SimpleNamespace(current_user=None)
        service = BackupService(self.db, auth)
        with self.assertRaises(BackupError):
            service.create_manual_backup(self.root / "not_allowed.db")
        with self.assertRaises(BackupError):
            service.set_auto_directory(self.root)
        auth.current_user = SimpleNamespace(is_admin=False)
        with self.assertRaises(BackupError):
            service.create_manual_backup(self.root / "not_allowed.db")
        auth.current_user = SimpleNamespace(is_admin=True)
        self.assertTrue(service.create_manual_backup(self.root / "allowed.db").exists())
        auth.current_user = None
        self.assertTrue(service.create_auto_backup().exists())

    def test_close_window_backups_once_before_quit(self):
        auth = SimpleNamespace(logout=Mock(), current_user=None)
        controller = SessionController(self.app, self.db, auth, self.service)
        with patch.object(self.app, "quit") as quit_app:
            controller.window_closed()
            quit_app.assert_called_once()
        controller.prepare_exit()
        self.assertTrue(controller.last_auto_backup_path.exists())
        self.assertEqual(len(self.service.recent_auto_backups()), 1)
        auth.logout.assert_called_once()
        controller.deleteLater()

    def test_cancel_login_also_creates_auto_backup(self):
        auth = SimpleNamespace(logout=Mock(), current_user=None, needs_initial_setup=False)
        controller = SessionController(self.app, self.db, auth, self.service)
        with patch("ui.session_controller.LoginDialog.exec", return_value=QDialog.DialogCode.Rejected), patch.object(self.app, "quit"):
            self.assertFalse(controller.open_login())
        self.assertTrue(controller.last_auto_backup_path.exists())
        controller.prepare_exit()
        self.assertEqual(len(self.service.recent_auto_backups()), 1)
        controller.deleteLater()

    def test_logout_waits_for_final_exit(self):
        auth = SimpleNamespace(logout=Mock(), current_user=None)
        controller = SessionController(self.app, self.db, auth, self.service)
        controller.window = MainWindow(self.db)
        controller.window.wait_for_data()
        controller.window.closed.connect(controller.window_closed)
        with patch("ui.session_controller.QTimer.singleShot"), patch.object(self.app, "quit"):
            controller.logout()
        self.assertEqual(self.service.recent_auto_backups(), [])
        controller.deleteLater()

    def test_exit_failure_retry_and_explicit_skip(self):
        retry_button = object()
        notice = Mock()
        notice.addButton.side_effect = [retry_button, object()]
        notice.clickedButton.return_value = retry_button
        service = Mock()
        expected = self.root / "recovered.db"
        service.create_auto_backup.side_effect = [BackupError("test error"), expected]
        controller = SessionController(self.app, self.db, SimpleNamespace(), service)
        with patch("ui.session_controller.QMessageBox", return_value=notice):
            controller.prepare_exit()
        self.assertEqual(controller.last_auto_backup_path, expected)
        self.assertEqual(service.create_auto_backup.call_count, 2)
        controller.prepare_exit()
        self.assertEqual(service.create_auto_backup.call_count, 2)
        controller.deleteLater()
        notice = Mock()
        notice.clickedButton.return_value = None
        failed = Mock()
        failed.create_auto_backup.side_effect = BackupError("test error")
        controller = SessionController(self.app, self.db, SimpleNamespace(), failed)
        with patch("ui.session_controller.QMessageBox", return_value=notice):
            controller.prepare_exit()
            controller.prepare_exit()
        failed.create_auto_backup.assert_called_once()
        notice.exec.assert_called_once()
        controller.deleteLater()

    def test_manual_backup_form_and_directory_selection(self):
        dialog = BackupDialog(self.service)
        saved = self.root / "manual_from_form.db"
        with patch("ui.backup_dialog.QFileDialog.getSaveFileName", return_value=(str(saved), "")):
            dialog.manual_backup()
        self.assertTrue(saved.exists())
        self.assertIn(str(saved.resolve()), dialog.status.text())
        folder = self.root / "chosen"
        folder.mkdir()
        with patch("ui.backup_dialog.QFileDialog.getExistingDirectory", return_value=str(folder)):
            dialog.choose_directory()
        self.assertEqual(self.service.auto_directory, folder.resolve())
        dialog.close()

    def test_database_errors_are_reported_as_backup_errors(self):
        self.db.conn.execute("PRAGMA query_only=ON")
        with self.assertRaises(BackupError):
            self.service.set_auto_directory(self.root)
        self.db.conn.execute("PRAGMA query_only=OFF")
        self.db.close()
        with self.assertRaises(BackupError):
            self.service.create_auto_backup()


if __name__ == "__main__":
    unittest.main()
