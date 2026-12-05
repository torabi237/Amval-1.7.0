"""لایه پایگاه داده SQLite برای دارایی‌های ثابت."""
from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime, timezone
import os
from pathlib import Path
import tempfile
import time
import uuid

from core.depreciation import Asset, CostEntry
from core.paths import default_database_path
from services.organization import FIELDS, Organization

DEFAULT_DB_PATH = default_database_path()
DATABASE_VERSION = 4

SCHEMA = """
CREATE TABLE IF NOT EXISTS assets (
    asset_code         TEXT PRIMARY KEY NOT NULL,
    title              TEXT NOT NULL DEFAULT '',
    purchase_date      TEXT NOT NULL,
    operation_date     TEXT NOT NULL,
    cost               REAL NOT NULL,
    salvage            REAL NOT NULL DEFAULT 0,
    prior_depreciation REAL NOT NULL DEFAULT 0,
    method             TEXT NOT NULL CHECK (method IN ('SL', 'DB')),
    rate               REAL NOT NULL DEFAULT 0,
    useful_life        REAL NOT NULL DEFAULT 0,
    created_at         TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at         TEXT DEFAULT CURRENT_TIMESTAMP
)
"""

_COLS = ("title", "purchase_date", "operation_date", "cost", "salvage",
         "prior_depreciation", "method", "rate", "useful_life", "asset_group", "tag_number",
         "account_code", "account_name", "reserve_account_code", "prior_months",
         "custody_kind", "custodian", "custody_date")

NEW_COLUMNS = {
    "asset_group": "TEXT NOT NULL DEFAULT 'unclassified'", "tag_number": "TEXT NOT NULL DEFAULT ''",
    "account_code": "TEXT NOT NULL DEFAULT ''", "account_name": "TEXT NOT NULL DEFAULT ''",
    "reserve_account_code": "TEXT NOT NULL DEFAULT ''", "prior_months": "INTEGER NOT NULL DEFAULT 0",
    "custody_kind": "TEXT NOT NULL DEFAULT 'public'", "custodian": "TEXT NOT NULL DEFAULT ''",
    "custody_date": "TEXT NOT NULL DEFAULT ''",
}
COST_COLS = ("entry_id", "description", "purchase_date", "cost", "salvage", "prior_depreciation",
             "method", "rate", "useful_life", "prior_months")


class DuplicateAssetError(Exception):
    """کد اموال تکراری."""


class DatabaseManager:
    def __init__(self, path: str | Path | None = None):
        self.path = str(default_database_path() if path is None else path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys=ON")
        # Avoid an immediate "database is locked" while a backup or read-only scan holds the file.
        self.conn.execute("PRAGMA busy_timeout=5000")
        self.schema_backup_path = None
        try:
            self.initialize_schema()
        except Exception:
            self.conn.close()
            raise

    def initialize_schema(self):
        if self.conn.in_transaction:
            raise ValueError("ارتقای ساختار در میانه عملیات ذخیره مجاز نیست.")
        version = self.conn.execute("PRAGMA user_version").fetchone()[0]
        if version > DATABASE_VERSION:
            raise ValueError("این بانک متعلق به نسخه جدیدتر برنامه است؛ نسخه برنامه را ارتقا دهید.")
        if version < DATABASE_VERSION and self.path != ":memory:" and self.conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='assets'").fetchone():
            self.schema_backup_path = self._backup_before_schema_upgrade(version)
        with self.conn:
            self.conn.execute("BEGIN IMMEDIATE")
            self.conn.execute(SCHEMA)
            existing = {r[1] for r in self.conn.execute("PRAGMA table_info(assets)")}
            for name, definition in NEW_COLUMNS.items():
                if name not in existing:
                    self.conn.execute(f"ALTER TABLE assets ADD COLUMN {name} {definition}")
            if "tag_number" not in existing:
                self.conn.execute("UPDATE assets SET tag_number=asset_code")
            self.conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS unique_asset_tag "
                              "ON assets(tag_number) WHERE tag_number <> ''")
            self.conn.execute("CREATE INDEX IF NOT EXISTS assets_by_purchase ON assets(purchase_date)")
            self.conn.execute("CREATE TABLE IF NOT EXISTS asset_costs ("
                "asset_code TEXT NOT NULL REFERENCES assets(asset_code) ON DELETE CASCADE, "
                "entry_id TEXT NOT NULL, description TEXT NOT NULL, purchase_date TEXT NOT NULL, "
                "cost REAL NOT NULL, salvage REAL NOT NULL DEFAULT 0, prior_depreciation REAL NOT NULL DEFAULT 0, "
                "method TEXT NOT NULL, rate REAL NOT NULL DEFAULT 0, useful_life REAL NOT NULL DEFAULT 0, "
                "prior_months INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(asset_code, entry_id))")
            self.conn.execute("CREATE TABLE IF NOT EXISTS custody_history ("
                "id INTEGER PRIMARY KEY, asset_code TEXT NOT NULL REFERENCES assets(asset_code) ON DELETE CASCADE, "
                "custody_kind TEXT NOT NULL, custodian TEXT NOT NULL DEFAULT '', "
                "effective_date TEXT NOT NULL, recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)")
            self.conn.execute("CREATE INDEX IF NOT EXISTS custody_by_asset "
                              "ON custody_history(asset_code, effective_date)")
            if version < 2:
                self.conn.execute("INSERT INTO custody_history(asset_code,custody_kind,custodian,effective_date) "
                    "SELECT asset_code,custody_kind,custodian,CASE WHEN custody_date='' THEN purchase_date ELSE custody_date END "
                    "FROM assets WHERE NOT EXISTS (SELECT 1 FROM custody_history h WHERE h.asset_code=assets.asset_code)")
            columns = ", ".join(f"{key} TEXT NOT NULL DEFAULT ''" for key, _ in FIELDS)
            self.conn.execute(
                f"CREATE TABLE IF NOT EXISTS organization (id INTEGER PRIMARY KEY CHECK (id = 1), "
                f"{columns}, logo BLOB NOT NULL DEFAULT X'')"
            )
            self.conn.execute("CREATE TABLE IF NOT EXISTS activity_log (id INTEGER PRIMARY KEY, "
                              "event TEXT NOT NULL, username TEXT NOT NULL DEFAULT '', "
                              "details TEXT NOT NULL DEFAULT '', created_at TEXT DEFAULT CURRENT_TIMESTAMP)")
            from services.fiscal_service import SCHEMA as FISCAL_SCHEMA
            for statement in FISCAL_SCHEMA:
                self.conn.execute(statement)
            from services.import_drafts import SCHEMA as IMPORT_SCHEMA
            for statement in IMPORT_SCHEMA:
                self.conn.execute(statement)
            self.conn.execute(f"PRAGMA user_version={DATABASE_VERSION}")

    def _backup_before_schema_upgrade(self, previous_version):
        folder = Path(self.path).resolve().parent / "backups"
        temporary = None
        try:
            folder.mkdir(parents=True, exist_ok=True)
            descriptor, name = tempfile.mkstemp(prefix=".schema_backup_", suffix=".tmp", dir=folder)
            os.close(descriptor)
            temporary = Path(name)
            deadline = time.monotonic() + 15
            def progress(status, remaining, total):
                if status in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED) and time.monotonic() > deadline:
                    raise ValueError("بانک درگیر عملیات دیگری است؛ ارتقای ساختار انجام نشد.")
            with closing(sqlite3.connect(temporary)) as target:
                self.conn.backup(target, pages=256, progress=progress, sleep=0.05)
                target.execute("PRAGMA journal_mode=DELETE")
                if target.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                    raise ValueError("نسخه ایمنی پیش از ارتقای ساختار سالم نیست.")
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
            destination = folder / f"{Path(self.path).stem}_before_schema_{previous_version}_to_{DATABASE_VERSION}_{stamp}_{uuid.uuid4().hex[:8]}.db"
            os.replace(temporary, destination)
            temporary = None
            return destination
        except (OSError, sqlite3.Error) as error:
            raise ValueError(f"بک‌آپ ایمنی پیش از ارتقای ساختار تهیه نشد؛ بانک تغییر نکرد.\n{error}") from error
        finally:
            if temporary:
                temporary.unlink(missing_ok=True)

    def log_event(self, event, username="", details=""):
        with self.conn:
            self.conn.execute("INSERT INTO activity_log(event, username, details) VALUES (?, ?, ?)",
                              (event, username, details))

    def get_organization(self) -> Organization:
        row = self.conn.execute("SELECT * FROM organization WHERE id = 1").fetchone()
        if row is None:
            return Organization()
        return Organization(**{key: row[key] for key, _ in FIELDS}, logo=bytes(row["logo"]))

    def save_organization(self, organization: Organization) -> None:
        keys = [key for key, _ in FIELDS] + ["logo"]
        values = [getattr(organization, key) for key in keys]
        with self.conn:
            self.conn.execute(
                f"INSERT INTO organization (id, {', '.join(keys)}) "
                f"VALUES (1, {', '.join('?' for _ in keys)}) "
                f"ON CONFLICT(id) DO UPDATE SET " + ", ".join(f"{key} = excluded.{key}" for key in keys),
                values,
            )

    # ---------- خواندن ----------
    def _to_asset(self, row: sqlite3.Row) -> Asset:
        costs = self.conn.execute("SELECT * FROM asset_costs WHERE asset_code=? ORDER BY purchase_date, entry_id",
                                  (row["asset_code"],)).fetchall()
        return Asset(asset_code=row["asset_code"], **{c: row[c] for c in _COLS},
                     cost_entries=[CostEntry(**{c: item[c] for c in COST_COLS}) for item in costs])

    def exists(self, asset_code: str) -> bool:
        cur = self.conn.execute("SELECT 1 FROM assets WHERE asset_code = ?", (asset_code,))
        return cur.fetchone() is not None

    def get_asset(self, asset_code: str) -> Asset | None:
        row = self.conn.execute("SELECT * FROM assets WHERE asset_code = ?", (asset_code,)).fetchone()
        return self._to_asset(row) if row else None

    def iter_asset_batches(self, size=250):
        from services.asset_pages import asset_batches
        yield from asset_batches(self.conn, size)

    def all_assets(self):
        return [asset for batch in self.iter_asset_batches() for asset in batch]

    def _values(self, a: Asset):
        return tuple(getattr(a, c) for c in _COLS)

    def _insert(self, a: Asset) -> None:
        self._check_fiscal_write(a)
        self.conn.execute(
            f"INSERT INTO assets (asset_code, {', '.join(_COLS)}) VALUES (?{', ?' * len(_COLS)})",
            (a.asset_code, *self._values(a)),
        )
        self._record_custody(a)
        self._save_costs(a)

    def _update(self, a: Asset) -> int:
        self._check_fiscal_write(a)
        old = self.get_asset(a.asset_code)
        if old:
            self._check_custody_change(old, a)
        sets = ", ".join(f"{c} = ?" for c in _COLS)
        cur = self.conn.execute(
            f"UPDATE assets SET {sets}, updated_at = CURRENT_TIMESTAMP WHERE asset_code = ?",
            (*self._values(a), a.asset_code),
        )
        if cur.rowcount:
            if old and (old.custody_kind, old.custodian, old.custody_date) != (a.custody_kind, a.custodian, a.custody_date):
                self._record_custody(a)
            self._save_costs(a)
        return cur.rowcount

    def _check_fiscal_write(self, asset, *, deleting=False):
        from services.fiscal_service import check_asset_write
        if not self.conn.in_transaction:
            self.conn.execute("BEGIN IMMEDIATE")
        check_asset_write(self.conn, asset, deleting=deleting)

    def _check_custody_change(self, old, new):
        changed = (old.custody_kind, old.custodian, old.custody_date) != (new.custody_kind, new.custodian, new.custody_date)
        if changed:
            if not new.custody_date:
                raise ValueError("برای تغییر تحویل‌گیرنده یا وضعیت عمومی، تاریخ انتقال لازم است.")
            latest = self.conn.execute("SELECT MAX(effective_date) FROM custody_history WHERE asset_code=?",
                                       (new.asset_code,)).fetchone()[0]
            if latest and new.custody_date < latest:
                raise ValueError("تاریخ انتقال نمی‌تواند پیش از آخرین تحویل ثبت‌شده باشد.")

    def _record_custody(self, asset):
        self.conn.execute("INSERT INTO custody_history(asset_code,custody_kind,custodian,effective_date) VALUES (?,?,?,?)",
            (asset.asset_code, asset.custody_kind, asset.custodian, asset.custody_date or asset.purchase_date))

    def custody_history(self, code):
        return [dict(row) for row in self.conn.execute(
            "SELECT * FROM custody_history WHERE asset_code=? ORDER BY effective_date,id", (code,))]

    def _save_costs(self, asset):
        for entry in asset.cost_entries:
            self.conn.execute(f"INSERT INTO asset_costs(asset_code,{','.join(COST_COLS)}) "
                f"VALUES (?{',?' * len(COST_COLS)}) ON CONFLICT(asset_code,entry_id) DO UPDATE SET "
                + ",".join(f"{c}=excluded.{c}" for c in COST_COLS[1:]),
                (asset.asset_code, *(getattr(entry, c) for c in COST_COLS)))
        # Keep the stored layers identical to the in-memory asset so a removed layer can
        # never keep calculating on the saved row. Closed-year layers stay protected by
        # _check_fiscal_write, which runs before this method.
        kept = [entry.entry_id for entry in asset.cost_entries]
        if kept:
            self.conn.execute(
                "DELETE FROM asset_costs WHERE asset_code=? AND entry_id NOT IN ("
                + ",".join("?" for _ in kept) + ")",
                (asset.asset_code, *kept))
        else:
            self.conn.execute("DELETE FROM asset_costs WHERE asset_code=?", (asset.asset_code,))

    def save_cost_entry(self, code, entry):
        asset = self.get_asset(code)
        if not asset:
            raise ValueError("دارایی مادر یافت نشد.")
        asset.cost_entries = [item for item in asset.cost_entries if item.entry_id != entry.entry_id] + [entry]
        asset.validate()
        with self.conn:
            self._check_fiscal_write(asset)
            self._save_costs(asset)

    def delete_cost_entry(self, code, entry_id):
        with self.conn:
            self.conn.execute("BEGIN IMMEDIATE")
            asset = self.get_asset(code)
            if asset:
                asset.cost_entries = [entry for entry in asset.cost_entries if entry.entry_id != entry_id]
                self._check_fiscal_write(asset)
            self.conn.execute("DELETE FROM asset_costs WHERE asset_code=? AND entry_id=?", (code, entry_id))

    def add_asset(self, asset: Asset) -> None:
        asset.validate()
        try:
            with self.conn:
                self._insert(asset)
        except sqlite3.IntegrityError as e:
            raise DuplicateAssetError("شناسه ورود یا شماره برچسب قبلاً ثبت شده است.") from e

    def update_asset(self, asset: Asset) -> None:
        asset.validate()
        try:
            with self.conn:
                if self._update(asset) == 0:
                    raise KeyError(f"شناسه ورود «{asset.asset_code}» یافت نشد.")
        except sqlite3.IntegrityError as error:
            raise DuplicateAssetError("شماره برچسب قبلاً ثبت شده است.") from error

    def delete_assets(self, codes: list[str]) -> int:
        with self.conn:
            self.conn.execute("BEGIN IMMEDIATE")
            for code in codes:
                asset = self.get_asset(code)
                if asset:
                    self._check_fiscal_write(asset, deleting=True)
            cur = self.conn.executemany("DELETE FROM assets WHERE asset_code = ?", [(c,) for c in codes])
            return cur.rowcount

    def _upsert_one(self, asset, overwrite):
        asset.validate()
        if self.exists(asset.asset_code):
            if not overwrite:
                return 2
            old = self.get_asset(asset.asset_code)
            # Import never drops costs that are not present in this file.
            entries = {entry.entry_id: entry for entry in old.cost_entries}
            entries.update({entry.entry_id: entry for entry in asset.cost_entries})
            asset.cost_entries = list(entries.values())
            asset.validate()
            self._update(asset)
            return 1
        self._insert(asset)
        return 0

    def upsert_many(self, assets: list[Asset], overwrite: bool) -> tuple[int, int, int]:
        """(درج‌شده، به‌روزشده، ردشده). کل عملیات در یک تراکنش است."""
        counts = [0, 0, 0]
        with self.conn:
            for asset in assets:
                counts[self._upsert_one(asset, overwrite)] += 1
        return tuple(counts)

    def upsert_valid_many(self, assets: list[Asset], overwrite: bool, *, on_complete=None):
        """Skip row-level errors; an unexpected storage failure rolls back the entire batch."""
        counts, failures = [0, 0, 0], []
        with self.conn:
            if not self.conn.in_transaction:
                self.conn.execute('BEGIN IMMEDIATE')
            for asset in assets:
                self.conn.execute('SAVEPOINT import_row')
                try:
                    outcome = self._upsert_one(asset, overwrite)
                except (ValueError, sqlite3.IntegrityError) as error:
                    self.conn.execute('ROLLBACK TO SAVEPOINT import_row')
                    message = ('شناسه ورود یا شماره برچسب قبلاً ثبت شده است.'
                               if isinstance(error, sqlite3.IntegrityError) else str(error))
                    failures.append((asset.asset_code, message))
                else:
                    counts[outcome] += 1
                finally:
                    self.conn.execute('RELEASE SAVEPOINT import_row')
            if on_complete is not None:
                on_complete(counts, failures)
        return (*counts, failures)

    def close(self) -> None:
        self.conn.close()
