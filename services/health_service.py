"""بررسی تطبیق مبالغ و سلامت داده؛ فقط خواندنی و مستقل از رابط کاربری.

این سرویس هیچ داده‌ای را تغییر نمی‌دهد و برای دو حالت کار می‌کند:
- سال باز: محاسبه از روی اطلاعات جاری و کنترل تراز هر دارایی و هر لایه هزینه.
- سال بسته‌شده: کنترل اطلاعات قطعی ذخیره‌شده و جمع‌های دوره، بدون محاسبه مجدد.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import math

from core.depreciation import aggregate_results
from core.jalali_util import parse_jalali
from services.asset_pages import asset_batches
from services.fiscal_service import FiscalCalculator, period

# اختلاف یک ریالی ناشی از گردکردن قابل قبول است؛ بیشتر از آن یعنی ناسازگاری واقعی.
TOLERANCE = 0.51
SEVERITY_ORDER = {"critical": 0, "warning": 1, "info": 2}
SEVERITY_LABELS = {"critical": "خطا", "warning": "هشدار", "info": "اطلاع"}


@dataclass(frozen=True)
class Finding:
    severity: str
    code: str
    asset_code: str
    title: str
    message: str


@dataclass
class ScanResult:
    year: int
    asset_count: int
    findings: list[Finding]

    def count(self, severity: str) -> int:
        return sum(1 for item in self.findings if item.severity == severity)

    @property
    def has_critical(self) -> bool:
        return any(item.severity == "critical" for item in self.findings)


def _finite(*values) -> bool:
    return all(isinstance(value, (int, float)) and not isinstance(value, bool)
               and math.isfinite(value) for value in values)


class HealthService:
    def __init__(self, connection, year: int, progress=None):
        self.conn = connection
        self.year = int(year)
        self.progress = progress

    def scan(self) -> ScanResult:
        findings: list[Finding] = []
        closed = period(self.conn, self.year)
        count = self._scan_closed(closed, findings) if closed else self._scan_open(findings)
        self._check_database(findings)
        findings.sort(key=lambda item: (SEVERITY_ORDER.get(item.severity, 9),
                                        item.code, item.asset_code))
        return ScanResult(self.year, count, findings)

    # ---------- کنترل‌های مشترک ----------
    def _add(self, findings, severity, code, asset_code, title, message):
        findings.append(Finding(severity, code, str(asset_code or ""), title, str(message)))

    def _check_fields(self, asset, findings):
        code, title = asset.asset_code, asset.title
        try:
            purchase_year = parse_jalali(asset.purchase_date).year
        except (ValueError, TypeError):
            self._add(findings, "critical", "invalid_purchase_date", code, "تاریخ خرید نامعتبر",
                      f"تاریخ خرید «{asset.purchase_date}» قابل خواندن نیست.")
            purchase_year = None
        if purchase_year is not None and purchase_year > self.year:
            return
        if not (asset.tag_number or "").strip():
            self._add(findings, "warning", "missing_tag", code, "شماره برچسب خالی",
                      "برای ردیابی فیزیکی دارایی، شماره برچسب ثبت کنید.")
        if asset.asset_group == "unclassified":
            self._add(findings, "warning", "unclassified_group", code, "گروه دارایی تعیین نشده",
                      "گروه، مبنای گزارش‌گیری و کنترل مشمول بودن استهلاک است.")
        if not _finite(asset.cost, asset.salvage, asset.prior_depreciation, asset.rate, asset.useful_life):
            self._add(findings, "critical", "invalid_amount", code, "مبلغ یا نرخ نامعتبر",
                      "مبالغ، نرخ و عمر مفید باید عدد متناهی و غیرمنفی باشند.")
            return
        if asset.cost <= 0:
            self._add(findings, "critical", "invalid_cost", code, "بهای تمام‌شده نامعتبر",
                      "بهای تمام‌شده باید بزرگ‌تر از صفر باشد.")
        if asset.salvage > asset.cost + TOLERANCE:
            self._add(findings, "critical", "salvage_above_cost", code, "اسقاط بیش از بهای تمام‌شده",
                      "ارزش اسقاط نمی‌تواند از بهای تمام‌شده بیشتر باشد.")
        if asset.prior_depreciation > asset.cost - asset.salvage + TOLERANCE:
            self._add(findings, "critical", "prior_exceeds_depreciable", code, "ذخیره قبلی بیش از حد مجاز",
                      "ذخیره قبلی نباید ارزش دفتری را از ارزش اسقاط کمتر کند.")
        if asset.depreciable:
            if asset.method == "SL" and asset.useful_life <= 0 and asset.rate <= 0:
                self._add(findings, "critical", "missing_depreciation_policy", code, "سیاست استهلاک ناقص",
                          "برای روش خط مستقیم، عمر مفید یا نرخ لازم است.")
            if asset.method == "DB" and asset.rate <= 0:
                self._add(findings, "critical", "missing_rate", code, "نرخ مانده نزولی خالی",
                          "برای روش مانده نزولی، نرخ استهلاک لازم است.")
            if asset.rate > 100:
                self._add(findings, "critical", "invalid_rate", code, "نرخ استهلاک نامعتبر",
                          "نرخ استهلاک نمی‌تواند بیش از ۱۰۰ درصد باشد.")
        elif asset.prior_depreciation > TOLERANCE:
            self._add(findings, "critical", "non_depreciable_reserve", code, "ذخیره برای دارایی غیرمشمول",
                      "دارایی غیرمشمول استهلاک نباید ذخیره استهلاک داشته باشد.")
        for entry in asset.cost_entries:
            if not _finite(entry.cost, entry.salvage, entry.prior_depreciation, entry.rate, entry.useful_life):
                self._add(findings, "critical", "invalid_layer_amount", code, "مبلغ لایه هزینه نامعتبر",
                          f"لایه «{entry.description}» مبلغ یا نرخ نامعتبر دارد.")
            elif entry.cost <= 0:
                self._add(findings, "critical", "invalid_layer_cost", code, "مبلغ لایه هزینه نامعتبر",
                          f"لایه «{entry.description}» باید بهای تمام‌شده بزرگ‌تر از صفر داشته باشد.")

    def _check_result(self, code, title, result, findings, layer_name=""):
        prefix = f"لایه «{layer_name}»: " if layer_name else ""
        if not _finite(result.cost_total, result.salvage_total, result.accumulated_start,
                       result.depreciation, result.accumulated_end, result.book_value_end):
            self._add(findings, "critical", "invalid_result", code, "نتیجه محاسبه نامعتبر",
                      prefix + "مبلغ محاسبه‌شده عدد معتبر نیست.")
            return
        if result.depreciation < -TOLERANCE:
            self._add(findings, "critical", "negative_depreciation", code, "استهلاک منفی",
                      prefix + "استهلاک دوره نمی‌تواند منفی باشد.")
        if result.accumulated_start > result.cost_total + TOLERANCE:
            self._add(findings, "critical", "reserve_exceeds_cost", code, "ذخیره بیش از بهای تمام‌شده",
                      prefix + "ذخیره ابتدای دوره از بهای تمام‌شده بیشتر است.")
        if abs(result.cost_total - result.accumulated_end - result.book_value_end) > TOLERANCE:
            self._add(findings, "critical", "balance_mismatch", code, "عدم تطبیق ارزش دفتری",
                      prefix + "بهای تمام‌شده با جمع ذخیره و ارزش دفتری برابر نیست.")
        if result.book_value_end < -TOLERANCE:
            self._add(findings, "critical", "negative_book_value", code, "ارزش دفتری منفی",
                      prefix + "ارزش دفتری پایان دوره منفی است.")
        if result.book_value_end < result.salvage_total - TOLERANCE:
            self._add(findings, "critical", "below_salvage", code, "ارزش دفتری کمتر از اسقاط",
                      prefix + "ارزش دفتری نباید از ارزش اسقاط کمتر شود.")
        if result.depreciation > TOLERANCE and result.months_active <= 0:
            self._add(findings, "critical", "depreciation_without_months", code, "استهلاک بدون ماه مشمول",
                      prefix + "برای دوره‌ای بدون ماه مشمول، استهلاک ثبت شده است.")
        if result.book_value_start <= TOLERANCE and result.cost_total > TOLERANCE and result.depreciation > TOLERANCE:
            self._add(findings, "critical", "fully_depreciated_but_active", code, "استهلاک پس از اتمام ارزش",
                      prefix + "دارایی در ابتدای دوره کاملاً مستهلک بوده اما استهلاک جدید دارد.")

    # ---------- سال باز ----------
    def _scan_open(self, findings) -> int:
        calculator = FiscalCalculator(self.conn, self.year)
        total = self.conn.execute("SELECT COUNT(*) FROM assets").fetchone()[0]
        done = 0
        if self.progress:
            self.progress(0, total)
        for batch in asset_batches(self.conn):
            included = []
            for asset in batch:
                try:
                    if parse_jalali(asset.purchase_date).year <= self.year:
                        included.append(asset)
                except (ValueError, TypeError):
                    included.append(asset)  # تاریخ نامعتبر در کنترل همان ردیف گزارش می‌شود.
            if not included:
                continue
            opening = calculator.opening_balances(included)
            for asset in included:
                done += 1
                try:
                    self._check_fields(asset, findings)
                    details = calculator.details(asset, opening.get(asset.asset_code))
                    result = aggregate_results(asset.asset_code, self.year, [item[3] for item in details])
                except (ValueError, TypeError, KeyError, OverflowError) as error:
                    self._add(findings, "critical", "calculation_failed", asset.asset_code,
                              "محاسبه انجام نشد", str(error))
                    continue
                self._check_result(asset.asset_code, asset.title, result, findings)
                for key, name, _layer, layer_result in details:
                    if layer_result.cost_total <= TOLERANCE:
                        continue  # لایه سال‌های آینده در این سال سهمی ندارد.
                    self._check_result(asset.asset_code, asset.title, layer_result, findings, name)
            if self.progress:
                self.progress(done, total)
        return done

    # ---------- سال بسته‌شده ----------
    def _scan_closed(self, closed, findings) -> int:
        rows = self.conn.execute(
            "SELECT asset_code, values_json FROM fiscal_assets WHERE fiscal_year=? ORDER BY asset_code",
            (self.year,)).fetchall()
        totals = [0.0, 0.0, 0.0, 0.0]
        count = 0
        for row in rows:
            count += 1
            code = row["asset_code"]
            try:
                values = json.loads(row["values_json"])
                if not isinstance(values, list) or len(values) < 25:
                    raise ValueError("ساختار ردیف گزارش کامل نیست.")
                title = str(values[1] or "")
                cost, salvage, accumulated_start = values[4], values[5], values[6]
                book_start, months = values[7], values[11]
                depreciation, accumulated_end, book_end = values[12], values[13], values[14]
            except (ValueError, TypeError, KeyError, json.JSONDecodeError) as error:
                self._add(findings, "critical", "invalid_frozen_row", code, "ردیف سال بسته‌شده نامعتبر",
                          str(error))
                continue
            required = [cost, salvage, accumulated_start, book_start, months, accumulated_end, book_end]
            if not _finite(*required) or (depreciation is not None and not _finite(depreciation)):
                self._add(findings, "critical", "invalid_frozen_amount", code, "مبلغ سال بسته‌شده نامعتبر",
                          "مبالغ ثبت‌شده در سابقه سال بسته‌شده عدد معتبر نیستند.")
                continue
            if abs(cost - accumulated_end - book_end) > TOLERANCE:
                self._add(findings, "critical", "balance_mismatch", code, "عدم تطبیق ارزش دفتری",
                          "در سابقه قطعی، بهای تمام‌شده با جمع ذخیره و ارزش دفتری برابر نیست.")
            if book_end < -TOLERANCE:
                self._add(findings, "critical", "negative_book_value", code, "ارزش دفتری منفی",
                          "ارزش دفتری ثبت‌شده منفی است.")
            if salvage > 0 and book_end < salvage - TOLERANCE:
                self._add(findings, "critical", "below_salvage", code, "ارزش دفتری کمتر از اسقاط",
                          "در سابقه قطعی، ارزش دفتری از ارزش اسقاط کمتر است.")
            if depreciation is not None and depreciation < -TOLERANCE:
                self._add(findings, "critical", "negative_depreciation", code, "استهلاک منفی",
                          "استهلاک ثبت‌شده در سال بسته‌شده منفی است.")
            totals[0] += cost
            totals[1] += depreciation or 0.0
            totals[2] += accumulated_end
            totals[3] += book_end
        stored = [closed["total_cost"], closed["total_depreciation"],
                  closed["total_accumulated"], closed["total_book_value"]]
        if count != closed["asset_count"]:
            self._add(findings, "critical", "period_count_mismatch", "", "تعداد دارایی دوره ناسازگار",
                      f"تعداد ثبت‌شده {closed['asset_count']} و تعداد ردیف‌های موجود {count} است.")
        for label, actual, recorded in zip(("بهای تمام‌شده", "استهلاک سال", "ذخیره پایان سال", "ارزش دفتری"),
                                           totals, stored):
            if abs(actual - recorded) > TOLERANCE:
                self._add(findings, "critical", "period_total_mismatch", "", f"جمع {label} دوره ناسازگار",
                          f"جمع ردیف‌ها {actual:,.0f} و مبلغ ثبت‌شده دوره {recorded:,.0f} ریال است.")
        return count

    # ---------- کنترل بانک ----------
    def _check_database(self, findings):
        try:
            integrity = [row[0] for row in self.conn.execute("PRAGMA quick_check")]
            if integrity != ["ok"]:
                self._add(findings, "critical", "database_integrity", "", "سلامت فایل بانک",
                          "بررسی داخلی SQLite مشکل گزارش کرد؛ پیش از ادامه از بک‌آپ تازه استفاده کنید.")
        except Exception as error:  # noqa: BLE001 — گزارش باید به‌جای توقف، مشکل را نشان دهد.
            self._add(findings, "warning", "database_integrity_unavailable", "", "بررسی فایل بانک انجام نشد",
                      str(error))
        try:
            if self.conn.execute("PRAGMA foreign_key_check").fetchone():
                self._add(findings, "critical", "broken_reference", "", "ارتباط داده‌ها نامعتبر",
                          "ردیفی به دارایی ناموجود ارجاع می‌دهد؛ بازیابی از بک‌آپ سالم بررسی شود.")
        except Exception as error:  # noqa: BLE001
            self._add(findings, "warning", "broken_reference_unavailable", "", "بررسی ارتباط داده‌ها انجام نشد",
                      str(error))
        try:
            duplicates = self.conn.execute(
                "SELECT tag_number, COUNT(*) FROM assets WHERE tag_number <> '' "
                "GROUP BY tag_number HAVING COUNT(*) > 1").fetchall()
        except Exception:  # noqa: BLE001 — بانک قدیمی ممکن است ستون برچسب نداشته باشد.
            duplicates = []
        for tag, number in duplicates:
            self._add(findings, "critical", "duplicate_tag", "", "شماره برچسب تکراری",
                      f"شماره برچسب «{tag}» برای {number} دارایی ثبت شده است.")
