import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from PyQt6.QtWidgets import QApplication
from services.backup_service import BackupError
from services.update_service import UpdateError
from ui.session_controller import SessionController


class UpdateFlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.db = Mock()
        self.auth = SimpleNamespace(current_user=SimpleNamespace(is_admin=True, username="admin"))
        self.backup = Mock()
        self.backup.auto_directory = Path("C:/test/backups")
        self.backup.filename.return_value = "before_update.db"
        self.backup.create_manual_backup.return_value = Path("C:/test/backups/before_update.db")
        self.controller = SessionController(self.app, self.db, self.auth, self.backup)
        self.controller.window = Mock()
        self.prepared = SimpleNamespace(version="1.2.0")

    def tearDown(self):
        self.controller.deleteLater()

    def test_failed_backup_or_installer_does_not_close_application(self):
        self.backup.create_manual_backup.side_effect = BackupError("disk full")
        with patch("ui.session_controller.UpdateService") as updater, patch("ui.session_controller.QMessageBox.warning"):
            self.controller.install_update(self.prepared)
            updater.assert_not_called()
        self.controller.window.close.assert_not_called()
        self.backup.create_manual_backup.side_effect = None
        with patch("ui.session_controller.UpdateService") as updater, patch("ui.session_controller.QMessageBox.warning"):
            updater.return_value.schedule.side_effect = UpdateError("cannot launch")
            self.controller.install_update(self.prepared)
        self.controller.window.close.assert_not_called()

    def test_success_requires_admin_and_closes_only_after_backup_and_schedule(self):
        self.auth.current_user.is_admin = False
        with patch("ui.session_controller.UpdateService") as updater, patch("ui.session_controller.QMessageBox.warning"):
            self.controller.install_update(self.prepared)
            self.backup.create_manual_backup.assert_not_called()
            updater.assert_not_called()
        self.auth.current_user.is_admin = True
        with patch("ui.session_controller.UpdateService") as updater:
            self.controller.install_update(self.prepared)
            updater.return_value.schedule.assert_called_once_with(self.prepared)
        self.controller.window.close.assert_called_once()
        self.assertTrue(self.controller._backup_handled)
