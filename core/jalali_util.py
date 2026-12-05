"""ابزارهای تاریخ شمسی و نرمال‌سازی متن/ارقام."""
from __future__ import annotations

import datetime as _dt
import numbers
import re

import jdatetime

_FA_DIGITS = "۰۱۲۳۴۵۶۷۸۹"
_AR_DIGITS = "٠١٢٣٤٥٦٧٨٩"
_TO_EN = {ord(c): str(i) for i, c in enumerate(_FA_DIGITS)}
_TO_EN.update({ord(c): str(i) for i, c in enumerate(_AR_DIGITS)})
_TO_FA = str.maketrans("0123456789", _FA_DIGITS)

_DATE_RE = re.compile(r"^(\d{4})\s*[/\-.]\s*(\d{1,2})\s*[/\-.]\s*(\d{1,2})$")


def normalize_digits(text) -> str:
    """ارقام فارسی/عربی را به لاتین تبدیل می‌کند."""
    return str(text).translate(_TO_EN)


def to_persian_digits(text) -> str:
    return str(text).translate(_TO_FA)


def normalize_text(text) -> str:
    """نرمال‌سازی برای جستجو: ارقام، ی/ک عربی، نیم‌فاصله، حروف کوچک."""
    s = normalize_digits(text).replace("ي", "ی").replace("ك", "ک").replace("\u200c", " ")
    return s.lower().strip()


def parse_jalali(value) -> jdatetime.date:
    """رشته (۱۴۰۲/۵/۱۵ ، 1402-05-15 ، 14020515)، عدد یا تاریخ میلادی را به تاریخ شمسی تبدیل می‌کند."""
    try:
        if isinstance(value, jdatetime.date):  # jdatetime.datetime هم زیرکلاس است
            return jdatetime.date(value.year, value.month, value.day)
        if isinstance(value, _dt.datetime):
            return jdatetime.date.fromgregorian(date=value.date())
        if isinstance(value, _dt.date):
            return jdatetime.date.fromgregorian(date=value)
        if isinstance(value, numbers.Real) and not isinstance(value, bool):
            text = str(int(value))
        else:
            text = normalize_digits(value).strip()
        m = _DATE_RE.match(text)
        if m:
            y, mo, d = (int(x) for x in m.groups())
        elif re.fullmatch(r"\d{8}", text):
            y, mo, d = int(text[:4]), int(text[4:6]), int(text[6:])
        else:
            raise ValueError
        if not 1200 <= y <= 1700:
            raise ValueError
        return jdatetime.date(y, mo, d)
    except (ValueError, TypeError, OverflowError):
        raise ValueError(f"تاریخ شمسی نامعتبر: {value!r}") from None


def format_jalali(d: jdatetime.date) -> str:
    return f"{d.year:04d}/{d.month:02d}/{d.day:02d}"


def normalize_jalali(value) -> str:
    """هر ورودی تاریخ را به قالب استاندارد YYYY/MM/DD برمی‌گرداند."""
    return format_jalali(parse_jalali(value))


def is_valid_jalali(value) -> bool:
    try:
        parse_jalali(value)
        return True
    except ValueError:
        return False


def current_jalali_year() -> int:
    return jdatetime.date.today().year


def months_active_in_year(start_date, fiscal_year: int, start_offset: int = 1) -> int:
    """تعداد ماه‌های مشمول استهلاک در سال مالی.

    start_offset=1: استهلاک از اول ماه بعد از تاریخ بهره‌برداری  -> 12 - ماه
    start_offset=0: استهلاک از اول ماه بهره‌برداری               -> 13 - ماه
    """
    d = parse_jalali(start_date)
    if d.year > fiscal_year:
        return 0
    if d.year < fiscal_year:
        return 12
    return max(0, min(12, 12 - d.month + (1 - start_offset)))
