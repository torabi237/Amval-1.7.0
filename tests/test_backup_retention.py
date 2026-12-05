"""نگهداشت نسخه‌های خودکار: فقط نسخه‌های auto قدیمی پاک می‌شوند."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import tempfile
import unittest

from core.depreciation import Asset
from database.db_manager import DatabaseManager
from services.backup_service import BackupService


class BackupRetentionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db = DatabaseManager(self.root / "assets.db")
        self.db.add_asset(Asset("001", "رایانه", "1402/01/01", "1402/01/01", 120000, useful_life=5))
        self.service = BackupService(self.db, directory=self.root / "backups")

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def test_pruning_keeps_newest_auto_backups_and_all_manual_ones(self):
        for _ in range(4):
            self.service.create_auto_backup()
        manual = self.service.create_manual_backup(self.service.auto_directory / "manual.db")
        removed = self.service._prune_auto_backups(keep=2)
        self.assertEqual(len(removed), 2)
        self.assertEqual(len(self.service.recent_auto_backups()), 2)
        self.assertTrue(manual.exists())

    def test_automatic_backup_survives_when_pruning_is_impossible(self):
        saved = self.service.create_auto_backup()
        self.assertTrue(saved.exists())


if __name__ == "__main__":
    unittest.main()
