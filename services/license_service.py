"""Offline signed device licenses, stored outside the database and backup files."""
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile

from core.paths import data_directory, resource_path
from core.product import PRODUCT_ID
from core.signatures import verify_envelope

LICENSE_DOMAIN = "AMVAL-LICENSE-v1"


class LicenseError(Exception):
    pass


def load_public_keys():
    try:
        from core.publisher_key import PUBLIC_KEYS
        keys = PUBLIC_KEYS
        if not isinstance(keys, dict) or not keys:
            raise ValueError("کلید عمومی تنظیم نشده است.")
        return keys
    except (ImportError, OSError, ValueError) as error:
        raise LicenseError("کلید اعتبارسنجی ناشر در برنامه موجود نیست.") from error


def device_code():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography", 0,
                            winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
            identity, _ = winreg.QueryValueEx(key, "MachineGuid")
        if not isinstance(identity, str) or not identity.strip():
            raise ValueError("شناسه خالی")
    except (ImportError, OSError, ValueError) as error:
        raise LicenseError("شناسه دستگاه قابل خواندن نیست؛ با پشتیبانی تماس بگیرید.") from error
    return hashlib.sha256((PRODUCT_ID + "|" + identity.strip().lower()).encode()).hexdigest().upper()


def utc_date(value):
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            raise ValueError("زمان بدون منطقه")
        return parsed.astimezone(timezone.utc)
    except (AttributeError, TypeError, ValueError) as error:
        raise LicenseError("تاریخ مجوز معتبر نیست.") from error


class LicenseService:
    def __init__(self, required=None, directory=None, public_keys=None, fingerprint=None, clock=None):
        self.required = getattr(sys, "frozen", False) if required is None else required
        self.directory = Path(directory) if directory else data_directory().parent / "licensing"
        self.path = self.directory / "license.json"
        self._public_keys = public_keys
        self._fingerprint = fingerprint
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    @property
    def fingerprint(self):
        return self._fingerprint or device_code()

    def validate(self, envelope):
        try:
            payload = verify_envelope(envelope, LICENSE_DOMAIN, self._public_keys or load_public_keys())
            fields = {"product", "license_id", "customer", "device", "issued_at", "expires_at"}
            if set(payload) != fields or payload["product"] != PRODUCT_ID:
                raise LicenseError("مجوز متعلق به این محصول نیست یا ساختار آن ناسازگار است.")
            if payload["device"] != self.fingerprint:
                raise LicenseError("این مجوز برای دستگاه دیگری صادر شده است.")
            if not all(isinstance(payload[key], str) and payload[key].strip() for key in ("license_id", "customer", "issued_at")):
                raise LicenseError("مشخصات مجوز ناقص است.")
            issued = utc_date(payload["issued_at"])
            now = self.clock().astimezone(timezone.utc)
            if issued > now + timedelta(minutes=5):
                raise LicenseError("تاریخ سیستم از زمان صدور مجوز عقب‌تر است.")
            expiry = utc_date(payload["expires_at"]) if payload["expires_at"] is not None else None
            if expiry is not None and (expiry <= issued or now >= expiry):
                raise LicenseError("مدت اعتبار مجوز پایان یافته یا بازه آن معتبر نیست.")
            return payload
        except (TypeError, ValueError) as error:
            raise LicenseError(str(error)) from error

    def current(self):
        try:
            if self.path.stat().st_size > 65536:
                raise LicenseError("فایل مجوز بیش از حد بزرگ است.")
            return self.validate(json.loads(self.path.read_text(encoding="utf-8")))
        except (OSError, ValueError) as error:
            raise LicenseError("مجوز معتبر نصب نشده است؛ فایل مجوز دستگاه را وارد کنید.") from error

    def require_valid(self):
        if self.required:
            return self.current()
        return None

    def install(self, source):
        temporary = None
        try:
            path = Path(source)
            if path.stat().st_size > 65536:
                raise LicenseError("فایل مجوز بیش از حد بزرگ است.")
            envelope = json.loads(path.read_text(encoding="utf-8"))
            result = self.validate(envelope)
            self.directory.mkdir(parents=True, exist_ok=True)
            descriptor, name = tempfile.mkstemp(prefix=".license_", dir=self.directory)
            temporary = Path(name)
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                json.dump(envelope, stream, ensure_ascii=False)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
            temporary = None
            return result
        except (OSError, ValueError) as error:
            raise LicenseError(f"ثبت مجوز ممکن نشد.\n{error}") from error
        finally:
            if temporary:
                temporary.unlink(missing_ok=True)
