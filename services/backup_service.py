"""نسخه سازگار SQLite با بررسی سلامت و جایگزینی اتمی فایل مقصد."""
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
import os
from pathlib import Path
import sqlite3
import tempfile
import time
import uuid

import jdatetime


AUTO_BACKUP_RETENTION = 30


class BackupError(Exception):
    pass


@dataclass(frozen=True)
class BackupFile:
    path: Path
    created_at: str
    size: int


class BackupService:
    def __init__(self, db, auth=None, directory=None):
        self.db = db
        self.auth = auth
        self._default_directory = Path(directory).resolve() if directory else (
            Path(db.path).resolve().parent / "backups" if db.path != ":memory:" else
            Path(__file__).resolve().parent.parent / "data" / "backups")
        with db.conn:
            db.conn.execute("CREATE TABLE IF NOT EXISTS backup_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")

    def _require_admin(self):
        if self.auth:
            try:
                user = self.auth.current_user
            except sqlite3.Error as error:
                raise BackupError(f"خواندن اطلاعات حساب ممکن نشد.\n{error}") from error
            if not user or not user.is_admin:
                raise BackupError("پشتیبان‌گیری، بازیابی و تنظیمات بک‌آپ فقط برای مدیر سیستم مجاز است.")

    @property
    def auto_directory(self) -> Path:
        try:
            row = self.db.conn.execute("SELECT value FROM backup_settings WHERE key = 'auto_directory'").fetchone()
        except sqlite3.Error as error:
            raise BackupError(f"خواندن تنظیمات بک‌آپ ممکن نشد.\n{error}") from error
        return Path(row[0]).resolve() if row else self._default_directory

    def set_auto_directory(self, directory):
        self._require_admin()
        if not str(directory).strip():
            raise BackupError("پوشه بک‌آپ را انتخاب کنید.")
        path = Path(directory).resolve()
        if not path.is_dir():
            raise BackupError("پوشه انتخاب‌شده وجود ندارد.")
        try:
            with self.db.conn:
                self.db.conn.execute("INSERT OR REPLACE INTO backup_settings VALUES ('auto_directory', ?)", (str(path),))
        except sqlite3.Error as error:
            raise BackupError(f"ذخیره پوشه بک‌آپ ممکن نشد.\n{error}") from error

    def filename(self, kind="manual") -> str:
        stem = Path(self.db.path).stem if self.db.path != ":memory:" else "assets"
        stamp = jdatetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        return f"{stem}_{kind}_{stamp}_{uuid.uuid4().hex[:8]}.db"

    def create_manual_backup(self, destination) -> Path:
        try:
            self._require_admin()
            return self._snapshot(destination)
        except (OSError, sqlite3.Error) as error:
            raise BackupError(f"تهیه نسخه پشتیبان ممکن نشد.\n{error}") from error

    def create_auto_backup(self) -> Path:
        try:
            saved = self._snapshot(self.auto_directory / self.filename("auto"))
            self._prune_auto_backups()
            return saved
        except (OSError, sqlite3.Error) as error:
            raise BackupError(f"تهیه نسخه پشتیبان خودکار ممکن نشد.\n{error}") from error

    def _prune_auto_backups(self, keep=AUTO_BACKUP_RETENTION) -> list[Path]:
        """Keep only the newest automatic snapshots; manual and safety backups are never touched."""
        try:
            directory = self.auto_directory
            stem = Path(self.db.path).stem if self.db.path != ":memory:" else "assets"
            files = sorted(directory.glob(f"{stem}_auto_*.db"),
                           key=lambda path: path.stat().st_mtime, reverse=True)
            removed = []
            for old in files[max(1, int(keep)):]:
                try:
                    old.unlink()
                    removed.append(old)
                except OSError:
                    pass  # A locked or already removed file must not fail a successful backup.
            return removed
        except (OSError, sqlite3.Error):
            return []

    def _snapshot(self, destination) -> Path:
        path = Path(destination).resolve()
        if self.db.conn.in_transaction:
            raise BackupError("عملیات ذخیره بانک هنوز کامل نشده است؛ پس از پایان عملیات دوباره تلاش کنید.")
        if self.db.path != ":memory:":
            source = Path(self.db.path).resolve()
            reserved = {source, Path(str(source) + "-wal"), Path(str(source) + "-shm"), Path(str(source) + "-journal")}
            if path in reserved or (source.exists() and path.exists() and os.path.samefile(source, path)):
                raise BackupError("مسیر بک‌آپ نباید فایل بانک اصلی یا فایل‌های جانبی آن باشد.")
        if any(Path(str(path) + suffix).exists() for suffix in ("-wal", "-shm", "-journal")):
            raise BackupError("مقصد دارای فایل‌های جانبی بانک است؛ یک نام فایل تازه انتخاب کنید.")
        temporary = None
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            descriptor, name = tempfile.mkstemp(prefix=".backup_", suffix=".tmp", dir=path.parent)
            os.close(descriptor)
            temporary = Path(name)
            busy_since = None

            def progress(status, remaining, total):
                nonlocal busy_since
                if status in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                    now = time.monotonic()
                    if busy_since is None:
                        busy_since = now
                    if now - busy_since > 10:
                        raise BackupError("بانک درگیر عملیات دیگری است؛ پس از پایان آن دوباره تلاش کنید.")
                else:
                    busy_since = None

            with closing(sqlite3.connect(str(temporary))) as target:
                self.db.conn.backup(target, pages=256, progress=progress, sleep=0.05)
                target.execute("PRAGMA journal_mode=DELETE")  # نسخه نهایی مستقل از فایل‌های WAL و SHM است.
                if target.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                    raise BackupError("بررسی سلامت نسخه پشتیبان موفق نبود.")
            os.replace(temporary, path)
            temporary = None
            return path
        except BackupError:
            raise
        except (OSError, sqlite3.Error) as error:
            raise BackupError(f"تهیه نسخه پشتیبان ممکن نشد؛ مسیر و فضای ذخیره را بررسی کنید.\n{error}") from error
        finally:
            if temporary is not None:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass  # فایل موقت نام بک‌آپ معتبر ندارد و به عنوان نسخه موفق نمایش داده نمی‌شود.

    def recent_auto_backups(self, limit=AUTO_BACKUP_RETENTION) -> list[BackupFile]:
        self._require_admin()
        stem = Path(self.db.path).stem if self.db.path != ":memory:" else "assets"
        directory = self.auto_directory
        if not directory.exists():
            return []
        files = sorted(directory.glob(f"{stem}_auto_*.db"), key=lambda path: path.stat().st_mtime, reverse=True)[:limit]
        return [BackupFile(path, jdatetime.datetime.fromgregorian(datetime=datetime.fromtimestamp(path.stat().st_mtime))
                           .strftime("%Y/%m/%d %H:%M:%S"), path.stat().st_size) for path in files]
