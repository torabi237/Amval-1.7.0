"""Validate a private snapshot before atomically restoring into the live connection."""
from contextlib import closing, contextmanager
from dataclasses import dataclass
import os
from pathlib import Path
import sqlite3
import tempfile
import time

from database.db_manager import DATABASE_VERSION, DatabaseManager, NEW_COLUMNS, COST_COLS
from services.auth_service import AuthService
from services.backup_service import BackupError
from services.organization import FIELDS


@dataclass(frozen=True)
class BackupInfo:
    path: Path
    asset_count: int
    user_count: int
    organization: str


@dataclass(frozen=True)
class RestoreResult:
    info: BackupInfo
    safety_backup: Path


def copy_database(source, destination):
    deadline = time.monotonic() + 15
    def progress(status, remaining, total):
        if status in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED) and time.monotonic() > deadline:
            raise BackupError("بانک در اختیار عملیات دیگری است؛ بازیابی انجام نشد.")
    source.backup(destination, pages=256, progress=progress, sleep=0.05)


def validate_snapshot(conn, path):
    if conn.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise BackupError("فایل بک‌آپ سالم نیست.")
    if conn.execute("PRAGMA user_version").fetchone()[0] > DATABASE_VERSION:
        raise BackupError("این بک‌آپ متعلق به نسخه جدیدتر برنامه است؛ ابتدا برنامه را ارتقا دهید.")
    objects = conn.execute("SELECT name, type FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall()
    if any(kind in ("trigger", "view") for _, kind in objects):
        raise BackupError("ساختار بک‌آپ با بانک برنامه سازگار نیست.")
    tables = {name for name, kind in objects if kind == "table"}
    if conn.execute('PRAGMA user_version').fetchone()[0] >= 4:
        from services.import_drafts import validate_archive
        try:
            validate_archive(conn)
        except (ValueError, TypeError, KeyError, sqlite3.Error) as error:
            raise BackupError('نواقص ورود در بک‌آپ معتبر نیست: '+str(error)) from error
    if conn.execute("PRAGMA user_version").fetchone()[0]>=3:
        from services.fiscal_service import PERIOD_COLUMNS,ASSET_COLUMNS,LAYER_COLUMNS
        for name,columns in (('fiscal_periods',PERIOD_COLUMNS),('fiscal_assets',ASSET_COLUMNS),('fiscal_layers',LAYER_COLUMNS)):
            if name not in tables or not columns.issubset({row[1] for row in conn.execute(f'PRAGMA table_info("{name}")')}):
                raise BackupError('سوابق سال‌های بسته‌شده در بک‌آپ موجود نیست یا ساختار آن ناسازگار است.')
        from services.fiscal_service import validate_fiscal_archive
        validate_fiscal_archive(conn)
    required = {
        "assets": {"asset_code", "title", "purchase_date", "operation_date", "cost", "salvage", "prior_depreciation", "method", "rate", "useful_life", "created_at", "updated_at"},
        "organization": {"id", "logo"} | {key for key, _ in FIELDS},
        "users": {"id", "username", "full_name", "password_hash", "role", "is_active", "must_change_password", "failed_attempts", "locked_until", "created_at", "updated_at"},
        "auth_settings": {"key", "value"}, "backup_settings": {"key", "value"},
        "activity_log": {"id", "event", "username", "details", "created_at"},
    }
    if conn.execute("PRAGMA user_version").fetchone()[0] >= 2:
        required["assets"] |= set(NEW_COLUMNS)
        required["asset_costs"] = {"asset_code"} | set(COST_COLS)
        required["custody_history"] = {"id", "asset_code", "custody_kind", "custodian", "effective_date", "recorded_at"}
        if not {"asset_costs", "custody_history"}.issubset(tables):
            raise BackupError("جداول هزینه‌های تکمیلی یا سوابق تحویل در بک‌آپ موجود نیست.")
        if conn.execute("PRAGMA foreign_key_check").fetchone():
            raise BackupError("ارتباط هزینه‌ها یا سوابق تحویل با دارایی‌ها در بک‌آپ معتبر نیست.")
    if "assets" not in tables:
        raise BackupError("فایل انتخاب‌شده بک‌آپ برنامه اموال نیست.")
    for name, columns in required.items():
        if name in tables and not columns.issubset({row[1] for row in conn.execute(f'PRAGMA table_info("{name}")')}):
            raise BackupError(f"ساختار جدول {name} ناسازگار است.")
    if "users" in tables:
        if "auth_settings" not in tables or not conn.execute("SELECT 1 FROM users WHERE role='admin' AND is_active=1 LIMIT 1").fetchone():
            raise BackupError("بک‌آپ حساب مدیر فعال و تنظیمات ورود معتبر ندارد.")
    asset_count = conn.execute("SELECT count(*) FROM assets").fetchone()[0]
    users = conn.execute("SELECT count(*) FROM users").fetchone()[0] if "users" in tables else 0
    org = conn.execute("SELECT name FROM organization WHERE id=1").fetchone() if "organization" in tables else None
    return BackupInfo(path, asset_count, users, org[0] if org else "")


class RestoreService:
    def __init__(self, backup_service):
        self.backup = backup_service
        self.db = backup_service.db

    @contextmanager
    def staged(self, source):
        self.backup._require_admin()
        path = Path(source).resolve()
        if not path.is_file():
            raise BackupError("فایل بک‌آپ پیدا نشد.")
        if self.db.conn.in_transaction:
            raise BackupError("ابتدا عملیات ذخیره جاری را کامل کنید.")
        if self.db.path != ":memory:":
            live = Path(self.db.path).resolve()
            if path in {live, *[Path(str(live) + s) for s in ("-wal", "-shm", "-journal")]} or os.path.samefile(path, live):
                raise BackupError("برای بازیابی، فایل بک‌آپ مستقل از بانک اصلی را انتخاب کنید.")
        try:
            with tempfile.TemporaryDirectory(prefix="amval_restore_") as directory:
                staged_path = Path(directory) / "staged.db"
                with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as reader, closing(sqlite3.connect(staged_path)) as stage:
                    reader.execute("PRAGMA trusted_schema=OFF")
                    copy_database(reader, stage)
                    stage.execute("PRAGMA trusted_schema=OFF")
                    info = validate_snapshot(stage, path)
                    yield stage, info, staged_path
        except (OSError, sqlite3.Error, ValueError) as error:
            raise BackupError(f"بازیابی ممکن نشد.\n{error}") from error

    def inspect(self, source):
        with self.staged(source) as (_, info, _):
            return info

    def restore(self, source):
        with self.staged(source) as (stage, info, staged_path):
            # Migrations, account initialization and settings run on the copy, before live writes.
            auth = self.backup.auth
            username = auth.current_user.username if auth and auth.current_user else ""
            folder = self.backup.auto_directory
            with closing(DatabaseManager(staged_path)) as migrated:
                for batch in migrated.iter_asset_batches():
                    for asset in batch:
                        asset.validate()
                AuthService(migrated)
                with migrated.conn:
                    migrated.conn.execute("CREATE TABLE IF NOT EXISTS backup_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
                    migrated.conn.execute("INSERT OR REPLACE INTO backup_settings VALUES ('auto_directory', ?)", (str(folder),))
                migrated.log_event("restore", username, str(info.path))
            safety = self.backup.create_manual_backup(folder / self.backup.filename("before_restore"))
            copy_database(stage, self.db.conn)
            if auth:
                auth.logout()
            return RestoreResult(info, safety)
