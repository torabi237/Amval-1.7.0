from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from database.db_manager import DatabaseManager, DATABASE_VERSION, SCHEMA


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.path = self.root / "legacy.db"
        with closing(sqlite3.connect(self.path)) as conn:
            conn.execute(SCHEMA)
            conn.execute("INSERT INTO assets(asset_code,title,purchase_date,operation_date,cost,method,useful_life) VALUES ('01','sample','1402/01/01','1402/01/01',100000,'SL',5)")
            conn.commit()

    def tearDown(self):
        self.temp.cleanup()

    def test_upgrade_preserves_data_and_creates_pre_migration_backup(self):
        with closing(DatabaseManager(self.path)) as db:
            self.assertEqual(db.get_asset("01").cost, 100000)
            self.assertEqual(db.conn.execute("PRAGMA user_version").fetchone()[0], DATABASE_VERSION)
            self.assertTrue(db.schema_backup_path.is_file())
            with closing(sqlite3.connect(db.schema_backup_path)) as snapshot:
                self.assertEqual(snapshot.execute("PRAGMA user_version").fetchone()[0], 0)
                self.assertEqual(snapshot.execute("SELECT cost FROM assets WHERE asset_code='01'").fetchone()[0], 100000)
                self.assertFalse(snapshot.execute("SELECT 1 FROM sqlite_master WHERE name='activity_log'").fetchone())

    def test_failed_safety_backup_prevents_schema_changes(self):
        with patch("database.db_manager.os.replace", side_effect=PermissionError("disk unavailable")):
            with self.assertRaises(ValueError):
                DatabaseManager(self.path)
        with closing(sqlite3.connect(self.path)) as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 0)
            self.assertFalse(conn.execute("SELECT 1 FROM sqlite_master WHERE name='activity_log'").fetchone())
            self.assertEqual(conn.execute("SELECT cost FROM assets").fetchone()[0], 100000)
        self.assertFalse(list((self.root / "backups").glob(".schema_backup_*")))

    def test_schema_changes_roll_back_if_later_migration_step_fails(self):
        original_connect = sqlite3.connect
        class FailingConnection(sqlite3.Connection):
            def execute(self, sql, *args, **kwargs):
                if "CREATE TABLE IF NOT EXISTS activity_log" in sql:
                    raise sqlite3.OperationalError("failed later schema step")
                return super().execute(sql, *args, **kwargs)
        def connect(*args, **kwargs):
            return original_connect(*args, factory=FailingConnection, **kwargs)
        with patch("database.db_manager.sqlite3.connect", side_effect=connect):
            with self.assertRaises(sqlite3.OperationalError):
                DatabaseManager(self.path)
        with closing(original_connect(self.path)) as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 0)
            self.assertFalse(conn.execute("SELECT 1 FROM sqlite_master WHERE name='organization'").fetchone())
            self.assertEqual(conn.execute("SELECT count(*) FROM assets").fetchone()[0], 1)
