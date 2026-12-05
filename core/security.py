"""هش رمز با PBKDF2؛ رمز ورودی بدون تغییر ارقام یا حروف بررسی می‌شود."""
import base64
import hashlib
import hmac
import secrets

ITERATIONS = 600_000
MAX_PASSWORD_LENGTH = 128


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(32)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, ITERATIONS)
    return "pbkdf2_sha256${}${}${}".format(
        ITERATIONS, base64.b64encode(salt).decode("ascii"), base64.b64encode(digest).decode("ascii"))


def verify_password(password: str, encoded: str) -> bool:
    if not isinstance(password, str) or len(password) > MAX_PASSWORD_LENGTH:
        return False
    try:
        algorithm, iterations, salt, stored = encoded.split("$")
        rounds = int(iterations)
        if algorithm != "pbkdf2_sha256" or not 100_000 <= rounds <= 2_000_000:
            return False
        salt_bytes = base64.b64decode(salt, validate=True)
        digest_bytes = base64.b64decode(stored, validate=True)
        if len(salt_bytes) != 32 or len(digest_bytes) != 32:
            return False
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt_bytes, rounds)
        return hmac.compare_digest(digest, digest_bytes)
    except (ValueError, TypeError):
        return False


# هزینه بررسی نام کاربری ناموجود نیز مشابه بررسی رمز یک کاربر است.
DUMMY_HASH = "pbkdf2_sha256${}${}${}".format(
    ITERATIONS, base64.b64encode(bytes(32)).decode("ascii"), base64.b64encode(bytes(32)).decode("ascii"))


def validate_new_password(password: str) -> None:
    if not isinstance(password, str) or not 8 <= len(password) <= MAX_PASSWORD_LENGTH:
        raise ValueError("رمز جدید باید بین ۸ تا ۱۲۸ نویسه داشته باشد.")
    if not password.strip():
        raise ValueError("رمز عبور نمی‌تواند فقط شامل فاصله باشد.")
