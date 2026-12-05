"""A shared issuer for graphical and command-line publisher tools."""
import base64
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import unicodedata
import uuid

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from core.paths import PROJECT_ROOT
from core.product import PRODUCT_ID
from core.signatures import sign_envelope
from core.windows_dpapi import transform
from services.license_service import LICENSE_DOMAIN, LicenseError, utc_date


class PublisherError(Exception):
    pass


def publisher_directory():
    return Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else PROJECT_ROOT


def normalize_device(value):
    value = str(value).translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))
    value = "".join(c for c in value if not c.isspace() and unicodedata.category(c) != "Cf").upper()
    if not re.fullmatch(r"[A-F0-9]{64}", value):
        raise PublisherError("کد دستگاه باید ۶۴ نویسه، شامل اعداد ۰ تا ۹ و حروف A تا F باشد. کد کامل را از فرم فعال‌سازی مشتری کپی کنید.")
    return value


class LicenseIssuer:
    def __init__(self, key_path=None, public_keys=None, clock=None):
        self.key_path = Path(key_path) if key_path else publisher_directory() / ".publisher/signing-key.dpapi"
        if public_keys is None:
            from core.publisher_key import PUBLIC_KEYS
            public_keys = PUBLIC_KEYS
        self.public_keys = public_keys
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self._session_key = None

    def signing_identity(self):
        if self._session_key is not None:
            return self._checked_identity(self._session_key)
        if not self.key_path.is_file():
            raise PublisherError("کلید ناشر پیدا نشد. فایل signing-key.dpapi موجود در پوشه .publisher پروژه را انتخاب کنید.")
        try:
            if self.key_path.stat().st_size > 65536:
                raise ValueError("invalid key size")
            key = Ed25519PrivateKey.from_private_bytes(transform(self.key_path.read_bytes(), decrypt=True))
        except (OSError, ValueError, RuntimeError) as error:
            raise PublisherError("کلید ناشر قابل خواندن نیست. این فایل با حساب ویندوزی که آن را ساخته محافظت شده است؛ از همان حساب استفاده کنید.") from error
        return self._checked_identity(key)

    def _checked_identity(self, key):
        if not isinstance(key, Ed25519PrivateKey):
            raise PublisherError("بک‌آپ باید حاوی کلید Ed25519 ناشر باشد.")
        public = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        key_id = hashlib.sha256(public).hexdigest()[:16]
        if self.public_keys.get(key_id) != base64.b64encode(public).decode("ascii"):
            raise PublisherError("کلید انتخاب‌شده متعلق به نسخه فعلی برنامه سمین افزار نیست.")
        return key, key_id

    def check_key(self):
        return self.signing_identity()[1]

    def export_encrypted(self, destination, password):
        if not isinstance(password, str) or len(password) < 12:
            raise PublisherError("رمز بک‌آپ کلید باید حداقل ۱۲ نویسه باشد.")
        key, _ = self.signing_identity()
        encoded = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                    serialization.BestAvailableEncryption(password.encode("utf-8")))
        path = Path(destination).expanduser().resolve()
        if path.exists():
            raise PublisherError("فایلی با این نام وجود دارد؛ نام دیگری برای بک‌آپ انتخاب کنید.")
        temporary = None
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            descriptor, name = tempfile.mkstemp(prefix=".key_backup_", suffix=".tmp", dir=path.parent)
            temporary = Path(name)
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(encoded)
                stream.flush()
                os.fsync(stream.fileno())
            os.rename(temporary, path)
            temporary = None
            return path
        except OSError as error:
            raise PublisherError("ذخیره بک‌آپ کلید ممکن نشد؛ دسترسی به پوشه را بررسی کنید.") from error
        finally:
            if temporary:
                temporary.unlink(missing_ok=True)

    def unlock_backup(self, source, password):
        path = Path(source)
        try:
            if path.stat().st_size > 65536:
                raise PublisherError("فایل بک‌آپ کلید بیش از حد بزرگ است.")
            encoded = path.read_bytes()
            if not encoded.startswith(b"-----BEGIN ENCRYPTED PRIVATE KEY-----"):
                raise PublisherError("فایل انتخاب‌شده بک‌آپ رمزگذاری‌شده کلید نیست.")
            key = serialization.load_pem_private_key(encoded, password.encode("utf-8"))
        except (OSError, ValueError, TypeError) as error:
            raise PublisherError("بک‌آپ باز نشد؛ رمز نادرست است یا فایل خراب یا غیرقابل خواندن است.") from error
        self._checked_identity(key)
        candidate = LicenseIssuer(self.key_path, self.public_keys, self.clock)
        candidate._session_key = key
        return candidate

    def validate_fields(self, device, customer, expires=None):
        device = normalize_device(device)
        customer = str(customer).strip()
        if not customer:
            raise PublisherError("نام مشتری یا سازمان را وارد کنید.")
        if len(customer) > 200:
            raise PublisherError("نام مشتری باید حداکثر ۲۰۰ نویسه باشد.")
        now = self.clock().astimezone(timezone.utc)
        try:
            expiry = utc_date(expires) if expires else None
        except LicenseError as error:
            raise PublisherError("تاریخ پایان اعتبار معتبر نیست.") from error
        if expiry and expiry <= now:
            raise PublisherError("تاریخ پایان اعتبار باید در آینده باشد.")
        return device, customer, now, expiry

    def issue(self, device, customer, destination, expires=None):
        device, customer, now, expiry = self.validate_fields(device, customer, expires)
        key, key_id = self.signing_identity()
        payload = {"product": PRODUCT_ID, "license_id": str(uuid.uuid4()), "customer": customer,
                   "device": device, "issued_at": now.isoformat(), "expires_at": expiry.isoformat() if expiry else None}
        encoded = json.dumps(sign_envelope(key, key_id, LICENSE_DOMAIN, payload), ensure_ascii=False, indent=2).encode("utf-8")
        path = Path(destination).expanduser().resolve()
        if path.exists():
            raise PublisherError("فایلی با این نام وجود دارد؛ نام دیگری برای مجوز انتخاب کنید. فایل موجود تغییر نمی‌کند.")
        temporary = None
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            descriptor, name = tempfile.mkstemp(prefix=".issuing_", suffix=".tmp", dir=path.parent)
            temporary = Path(name)
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(encoded)
                stream.flush()
                os.fsync(stream.fileno())
            # Windows rename fails if the destination exists, including a concurrent creation.
            os.rename(temporary, path)
            temporary = None
            return path
        except FileExistsError as error:
            raise PublisherError("فایل مقصد ایجاد شده است؛ یک نام دیگر انتخاب کنید.") from error
        except OSError as error:
            raise PublisherError("ذخیره مجوز ممکن نشد؛ دسترسی به پوشه و فضای آزاد را بررسی کنید.") from error
        finally:
            if temporary:
                temporary.unlink(missing_ok=True)
