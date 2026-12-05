"""احراز هویت، جلسه ورود و مدیریت کاربران در بانک موجود برنامه."""
from dataclasses import dataclass
import re
import sqlite3
import time

from core.security import DUMMY_HASH, hash_password, validate_new_password, verify_password


class AuthError(Exception):
    pass


@dataclass(frozen=True)
class User:
    id: int
    username: str
    full_name: str
    role: str
    is_active: bool
    must_change_password: bool

    @property
    def is_admin(self):
        return self.role == "admin"


SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    full_name TEXT NOT NULL DEFAULT '',
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('admin', 'user')),
    is_active INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0, 1)),
    must_change_password INTEGER NOT NULL DEFAULT 1 CHECK(must_change_password IN (0, 1)),
    failed_attempts INTEGER NOT NULL DEFAULT 0,
    locked_until REAL NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS auth_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
INVALID_LOGIN = "نام کاربری یا رمز عبور نادرست است یا ورود موقتاً مسدود شده است."


class AuthService:
    MAX_FAILURES = 5
    LOCK_SECONDS = 300

    def __init__(self, db, clock=time.time):
        self.db = db
        self.clock = clock
        self._current_id = None
        self._pending_id = None
        db.conn.executescript(SCHEMA)
        with db.conn:
            initialized = db.conn.execute("SELECT 1 FROM auth_settings WHERE key = 'initialized'").fetchone()
            if not initialized:
                count = db.conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
                if count == 0:
                    db.conn.execute(
                        "INSERT INTO users(username, full_name, password_hash, role) VALUES (?, ?, ?, ?)",
                        ("admin", "مدیر سیستم", hash_password("123456"), "admin"))
                else:
                    db.conn.execute("INSERT OR IGNORE INTO auth_settings VALUES ('setup_completed', '1')")
                db.conn.execute("INSERT INTO auth_settings VALUES ('initialized', '1')")

    @staticmethod
    def _user(row):
        return User(row["id"], row["username"], row["full_name"], row["role"],
                    bool(row["is_active"]), bool(row["must_change_password"])) if row else None

    def _row(self, user_id):
        return self.db.conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()

    @property
    def needs_initial_setup(self):
        return self.db.conn.execute("SELECT 1 FROM auth_settings WHERE key = 'setup_completed'").fetchone() is None

    @property
    def current_user(self):
        row = self._row(self._current_id)
        if row and row["is_active"] and not row["must_change_password"]:
            return self._user(row)
        self._current_id = None
        return None

    def logout(self):
        self._current_id = self._pending_id = None

    def _failed(self, row):
        expired = row["locked_until"] > 0 and row["locked_until"] <= self.clock()
        failures = 1 if expired else row["failed_attempts"] + 1
        until = self.clock() + self.LOCK_SECONDS if failures >= self.MAX_FAILURES else 0
        with self.db.conn:
            self.db.conn.execute("UPDATE users SET failed_attempts = ?, locked_until = ? WHERE id = ?",
                                 (failures, until, row["id"]))

    def authenticate(self, username: str, password: str) -> User:
        self.logout()
        row = self.db.conn.execute("SELECT * FROM users WHERE username = ?",
                                   (username.strip().lower(),)).fetchone()
        if not row or not row["is_active"] or row["locked_until"] > self.clock():
            verify_password(password, DUMMY_HASH)
            raise AuthError(INVALID_LOGIN)
        if not verify_password(password, row["password_hash"]):
            self._failed(row)
            raise AuthError(INVALID_LOGIN)
        with self.db.conn:
            self.db.conn.execute("UPDATE users SET failed_attempts = 0, locked_until = 0 WHERE id = ?", (row["id"],))
        if row["must_change_password"]:
            self._pending_id = row["id"]
        else:
            self._current_id = row["id"]
        return self._user(row)

    def _require_admin(self):
        user = self.current_user
        if not user or not user.is_admin:
            raise AuthError("مدیریت کاربران فقط برای مدیر سیستم مجاز است.")
        return user

    def change_password(self, current_password: str, new_password: str) -> User:
        user_id = self._pending_id or self._current_id
        row = self._row(user_id)
        if not row or not row["is_active"]:
            self.logout()
            raise AuthError("ابتدا وارد حساب کاربری شوید.")
        if row["locked_until"] > self.clock():
            raise AuthError("ورود این حساب موقتاً مسدود شده است. پس از ۵ دقیقه دوباره تلاش کنید.")
        if not verify_password(current_password, row["password_hash"]):
            self._failed(row)
            raise AuthError("رمز فعلی نادرست است.")
        try:
            validate_new_password(new_password)
        except ValueError as error:
            raise AuthError(str(error)) from None
        if verify_password(new_password, row["password_hash"]):
            raise AuthError("رمز جدید باید با رمز فعلی متفاوت باشد.")
        with self.db.conn:
            self.db.conn.execute(
                "UPDATE users SET password_hash = ?, must_change_password = 0, failed_attempts = 0, "
                "locked_until = 0, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (hash_password(new_password), user_id))
            if row["username"] == "admin":
                self.db.conn.execute("INSERT OR REPLACE INTO auth_settings VALUES ('setup_completed', '1')")
        self._current_id, self._pending_id = user_id, None
        return self.current_user

    def list_users(self) -> list[User]:
        self._require_admin()
        return [self._user(row) for row in self.db.conn.execute("SELECT * FROM users ORDER BY username")]

    def create_user(self, username, full_name, password, role="user") -> User:
        self._require_admin()
        username = username.strip().lower()
        if not re.fullmatch(r"[a-z0-9_.-]{3,64}", username):
            raise AuthError("نام کاربری باید ۳ تا ۶۴ نویسه و شامل حروف لاتین، عدد یا . _ - باشد.")
        if role not in ("admin", "user"):
            raise AuthError("نقش کاربر معتبر نیست.")
        if len(full_name.strip()) > 100:
            raise AuthError("نام نمایشی نباید بیش از ۱۰۰ نویسه باشد.")
        try:
            validate_new_password(password)
        except ValueError as error:
            raise AuthError(str(error)) from None
        try:
            with self.db.conn:
                cursor = self.db.conn.execute(
                    "INSERT INTO users(username, full_name, password_hash, role) VALUES (?, ?, ?, ?)",
                    (username, full_name.strip(), hash_password(password), role))
        except sqlite3.IntegrityError:
            raise AuthError("این نام کاربری قبلاً ثبت شده است.") from None
        return self._user(self._row(cursor.lastrowid))

    def set_active(self, user_id, active):
        actor = self._require_admin()
        row = self._row(user_id)
        if not row:
            raise AuthError("کاربر یافت نشد.")
        if not active:
            if actor.id == row["id"]:
                raise AuthError("نمی‌توانید حسابی را که با آن وارد شده‌اید غیرفعال کنید.")
            if row["is_active"] and row["role"] == "admin":
                count = self.db.conn.execute("SELECT COUNT(*) FROM users WHERE role = 'admin' AND is_active = 1").fetchone()[0]
                if count <= 1:
                    raise AuthError("آخرین مدیر فعال را نمی‌توان غیرفعال کرد.")
        with self.db.conn:
            self.db.conn.execute("UPDATE users SET is_active = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                                 (int(bool(active)), user_id))

    def reset_password(self, user_id, temporary_password):
        actor = self._require_admin()
        row = self._row(user_id)
        if not row:
            raise AuthError("کاربر یافت نشد.")
        if actor.id == row["id"]:
            raise AuthError("برای حساب خود از گزینه «تغییر رمز عبور» استفاده کنید.")
        try:
            validate_new_password(temporary_password)
        except ValueError as error:
            raise AuthError(str(error)) from None
        with self.db.conn:
            self.db.conn.execute("UPDATE users SET password_hash = ?, must_change_password = 1, "
                                 "failed_attempts = 0, locked_until = 0, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                                 (hash_password(temporary_password), user_id))
