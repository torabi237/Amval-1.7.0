"""قالب فارسی برای نمایش؛ مقادیر محاسباتی و بانک مستقل می‌مانند."""
import re

import jdatetime

from core.jalali_util import normalize_digits, to_persian_digits

FONT_FAMILY = "B Nazanin"
MONEY_FORMAT = '[$-fa-IR]#,##0'
DECIMAL_FORMAT = '[$-fa-IR]0.##'
INTEGER_FORMAT = '[$-fa-IR]0'


def fa_text(value) -> str:
    text = str(value).replace("ي", "ی").replace("ك", "ک")
    # نشانی ایمیل و وب و مسیر فایل باید قابل کپی و استفاده بماند.
    if "@" in text or re.match(r"^(?:https?://|www\.|[A-Za-z]:[\\/])", text):
        return text
    return to_persian_digits(normalize_digits(text))


def fa_number(value, decimals=None, grouped=False) -> str:
    if value is None:
        return ""
    if decimals is None:
        try:
            number = float(value)
        except (TypeError, ValueError):
            return fa_text(value)
        if not (number == number) or number in (float("inf"), float("-inf")):
            return fa_text(value)
        # %g would switch to scientific notation for large amounts; keep grouped digits.
        if number.is_integer():
            text = f"{int(number):,d}" if grouped else f"{int(number):d}"
        else:
            text = f"{number:,.6f}" if grouped else f"{number:.6f}"
            text = text.rstrip("0").rstrip(".")
    else:
        text = f"{value:,.{decimals}f}" if grouped else f"{value:.{decimals}f}"
    return to_persian_digits(text).replace(",", "٬").replace(".", "٫")


def canonical_text(value) -> str:
    return normalize_digits(value).replace("ي", "ی").replace("ك", "ک").strip()


def today_label() -> str:
    date = jdatetime.date.today().aslocale(jdatetime.FA_LOCALE)
    return fa_text(date.strftime("%A، %d %B %Y"))
