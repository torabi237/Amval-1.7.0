import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from core.depreciation import Asset, CostEntry
from database.db_manager import DatabaseManager, DATABASE_VERSION
from services.auth_service import AuthService
from services.backup_service import BackupService, BackupError
from services.restore_service import RestoreService


class RestoreTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.db = DatabaseManager(self.root / "assets.db")
        self.db.add_asset(Asset("01", "دارایی قدیمی", "1402/01/01", "1402/01/01", 100000, useful_life=5))
        self.auth = AuthService(self.db)
        self.auth.authenticate("admin", "123456")
        self.auth.change_password("123456", "Owner-test-password-2026")
        self.backup = BackupService(self.db, self.auth)
        self.restore = RestoreService(self.backup)
        self.file = self.backup.create_manual_backup(self.root / "good.db")
        self.db.add_asset(Asset("02", "دارایی تازه", "1402/01/01", "1402/01/01", 200000, useful_life=5))

    def tearDown(self):
        self.db.close()
        self.temporary.cleanup()

    def test_restore_wal_preserves_safety_copy_and_invalidates_session(self):
        self.db.conn.execute("PRAGMA journal_mode=WAL")
        result = self.restore.restore(self.file)
        self.assertEqual(result.info.asset_count, 1)
        self.assertEqual(len(self.db.all_assets()), 1)
        self.assertIsNone(self.auth.current_user)
        with closing(sqlite3.connect(result.safety_backup)) as safety:
            self.assertEqual(safety.execute("SELECT count(*) FROM assets").fetchone()[0], 2)
        self.assertEqual(self.db.conn.execute("SELECT event,username FROM activity_log").fetchone()[0], "restore")
        self.auth.authenticate("admin", "Owner-test-password-2026")
        self.assertIsNotNone(self.auth.current_user)

    def test_restore_preserves_costs_and_transfer_history(self):
        from dataclasses import replace
        asset = self.db.get_asset("01")
        self.db.save_cost_entry("01", CostEntry("C1", "ارتقا", "1405/06/16", 60000, useful_life=5))
        asset = self.db.get_asset("01")
        self.db.update_asset(replace(asset, custody_kind="person", custodian="شخص اول", custody_date="1405/01/01"))
        snapshot = self.backup.create_manual_backup(self.root / "extended.db")
        self.db.delete_cost_entry("01", "C1")
        self.db.update_asset(replace(asset, custody_kind="person", custodian="شخص دوم", custody_date="1405/02/01"))
        self.restore.restore(snapshot)
        restored = self.db.get_asset("01")
        self.assertEqual(restored.cost_entries[0].cost, 60000)
        self.assertEqual(restored.custodian, "شخص اول")
        self.assertEqual(len(self.db.custody_history("01")), 2)

    def test_missing_cost_table_and_orphan_cost_are_rejected(self):
        with closing(sqlite3.connect(self.file)) as conn:
            conn.execute("INSERT INTO asset_costs(asset_code,entry_id,description,purchase_date,cost,method,useful_life) "
                         "VALUES ('missing','C1','orphan','1405/01/01',1000,'SL',5)")
            conn.commit()
        with self.assertRaises(BackupError):
            self.restore.restore(self.file)
        with closing(sqlite3.connect(self.file)) as conn:
            conn.execute("DROP TABLE asset_costs")
        with self.assertRaises(BackupError):
            self.restore.restore(self.file)
        self.assertEqual(len(self.db.all_assets()), 2)

    def test_invalid_files_never_modify_live_data(self):
        invalid = self.root / "invalid.db"
        invalid.write_bytes(b"not sqlite")
        foreign = self.root / "foreign.db"
        with closing(sqlite3.connect(foreign)) as conn:
            conn.execute("CREATE TABLE notes (text TEXT)")
        for path in (invalid, foreign, self.db.path):
            with self.assertRaises(BackupError):
                self.restore.restore(path)
            self.assertEqual(len(self.db.all_assets()), 2)
            self.assertIsNotNone(self.auth.current_user)

    def test_newer_schema_and_triggers_are_rejected(self):
        with closing(sqlite3.connect(self.file)) as conn:
            conn.execute(f"PRAGMA user_version={DATABASE_VERSION + 1}")
        with self.assertRaises(BackupError):
            self.restore.restore(self.file)
        with closing(sqlite3.connect(self.file)) as conn:
            conn.execute("PRAGMA user_version=0")
            conn.execute("CREATE TRIGGER unwanted AFTER INSERT ON assets BEGIN DELETE FROM assets; END")
        with self.assertRaises(BackupError):
            self.restore.restore(self.file)
        self.assertEqual(len(self.db.all_assets()), 2)

    def test_safety_failure_and_copy_failure_preserve_live_data(self):
        with patch.object(self.backup, "create_manual_backup", side_effect=BackupError("disk full")):
            with self.assertRaises(BackupError):
                self.restore.restore(self.file)
        self.assertEqual(len(self.db.all_assets()), 2)
        from services.restore_service import copy_database
        def fail_live(source, destination):
            if destination is self.db.conn:
                raise sqlite3.OperationalError("locked")
            copy_database(source, destination)
        with patch("services.restore_service.copy_database", side_effect=fail_live):
            with self.assertRaises(BackupError):
                self.restore.restore(self.file)
        self.assertEqual(len(self.db.all_assets()), 2)
        self.assertIsNotNone(self.auth.current_user)

    def test_role_and_transaction_checks(self):
        self.auth.logout()
        with self.assertRaises(BackupError):
            self.restore.inspect(self.file)
        self.auth.authenticate("admin", "Owner-test-password-2026")
        self.db.conn.execute("UPDATE assets SET title='pending' WHERE asset_code='01'")
        with self.assertRaises(BackupError):
            self.restore.restore(self.file)
        self.assertTrue(self.db.conn.in_transaction)
        self.db.conn.rollback()

    def test_legacy_backup_is_migrated_before_live_replacement(self):
        with closing(sqlite3.connect(self.file)) as conn:
            for table in ("users", "auth_settings", "backup_settings", "organization", "activity_log"):
                conn.execute(f"DROP TABLE {table}")
            conn.execute("PRAGMA user_version=0")
            conn.commit()
        self.restore.restore(self.file)
        self.assertEqual(self.db.conn.execute("PRAGMA user_version").fetchone()[0], DATABASE_VERSION)
        self.auth.authenticate("admin", "123456")
        self.assertIsNone(self.auth.current_user)

    def test_missing_active_admin_is_rejected(self):
        with closing(sqlite3.connect(self.file)) as conn:
            conn.execute("UPDATE users SET is_active=0")
            conn.commit()
        with self.assertRaises(BackupError):
            self.restore.restore(self.file)

    def test_partial_sqlite_copy_rolls_back_before_error_is_reported(self):
        with closing(sqlite3.connect(self.file)) as conn:
            conn.execute("CREATE TABLE extra_test_data(content BLOB)")
            conn.execute("INSERT INTO extra_test_data VALUES (zeroblob(2000000))")
            conn.commit()
        from services.restore_service import copy_database
        def fail_partial_copy(source, destination):
            if destination is self.db.conn:
                def cancel(status, remaining, total):
                    if remaining > 0:
                        raise sqlite3.OperationalError("cancel partial live copy")
                source.backup(destination, pages=1, progress=cancel)
            else:
                copy_database(source, destination)
        with patch("services.restore_service.copy_database", side_effect=fail_partial_copy):
            with self.assertRaises(BackupError):
                self.restore.restore(self.file)
        self.assertEqual(len(self.db.all_assets()), 2)
        self.assertEqual(self.db.conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        self.assertIsNotNone(self.auth.current_user)
