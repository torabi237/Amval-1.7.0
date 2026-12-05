"""محاسبه ماهانه با قاعده پانزدهم و مانده افتتاحیه ثابت پایان ۱۴۰۴."""
from __future__ import annotations
from dataclasses import dataclass, field, replace
from decimal import ROUND_HALF_UP, Decimal
import math
from core.asset_catalog import ASSET_GROUPS, is_depreciable
from core.jalali_util import normalize_digits, normalize_jalali, parse_jalali

METHOD_SL = "SL"
METHOD_DB = "DB"
METHOD_LABELS = {METHOD_SL: "خط مستقیم", METHOD_DB: "مانده نزولی"}
BASE_YEAR = 1405
DB_WRITEOFF_RATIO = 0.10


def round_rial(x: float) -> float:
    return float(Decimal(repr(float(x))).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def start_month(purchase_date):
    d = parse_jalali(purchase_date)
    return d.year * 12 + d.month - 1 + (d.day > 15)


def active_months(purchase_date, fiscal_year):
    return max(0, min(12, fiscal_year * 12 + 12 - max(fiscal_year * 12, start_month(purchase_date))))


@dataclass
class CostEntry:
    entry_id: str
    description: str
    purchase_date: str
    cost: float
    salvage: float = 0.0
    prior_depreciation: float = 0.0
    method: str = METHOD_SL
    rate: float = 0.0
    useful_life: float = 0.0
    prior_months: int = 0


@dataclass
class Asset:
    asset_code: str
    title: str
    purchase_date: str
    operation_date: str
    cost: float
    salvage: float = 0.0
    prior_depreciation: float = 0.0
    method: str = METHOD_SL
    rate: float = 0.0
    useful_life: float = 0.0
    asset_group: str = "unclassified"
    tag_number: str = ""
    account_code: str = ""
    account_name: str = ""
    reserve_account_code: str = ""
    prior_months: int = 0
    custody_kind: str = "public"
    custodian: str = ""
    custody_date: str = ""
    cost_entries: list[CostEntry] = field(default_factory=list)

    @property
    def depreciable(self):
        return is_depreciable(self.asset_group)

    def validate(self) -> "Asset":
        self.asset_code = normalize_digits(self.asset_code or "").strip()
        if not self.asset_code:
            raise ValueError("شناسه ورود دارایی خالی است.")
        self.title = (self.title or "").strip()
        self.tag_number = normalize_digits(self.tag_number or "").strip()
        self.account_code = normalize_digits(self.account_code or "").strip()
        self.reserve_account_code = normalize_digits(self.reserve_account_code or "").strip()
        self.account_name = (self.account_name or "").strip()
        if self.asset_group not in ASSET_GROUPS:
            raise ValueError("گروه دارایی معتبر نیست.")
        if not self.purchase_date:
            raise ValueError("تاریخ خرید باید وارد شود.")
        self.purchase_date = normalize_jalali(self.purchase_date)
        self.operation_date = normalize_jalali(self.operation_date or self.purchase_date)
        for name in ("cost", "salvage", "prior_depreciation", "rate", "useful_life", "prior_months"):
            value = getattr(self, name)
            if not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
                raise ValueError("مبالغ، نرخ و مدت باید عدد معتبر و غیرمنفی باشند.")
        if self.cost <= 0:
            raise ValueError("بهای تمام‌شده باید بزرگ‌تر از صفر باشد.")
        if self.salvage > self.cost or self.prior_depreciation > self.cost - self.salvage:
            raise ValueError("ذخیره قبلی نباید ارزش دفتری را از ارزش اسقاط کمتر کند.")
        if int(self.prior_months) != self.prior_months:
            raise ValueError("مدت استهلاک قبلی به ماه باید عدد صحیح باشد.")
        self.prior_months = int(self.prior_months)
        if self.rate > 100 or self.method not in METHOD_LABELS:
            raise ValueError("روش یا نرخ استهلاک معتبر نیست.")
        if self.depreciable:
            if self.method == METHOD_SL and self.useful_life <= 0 and self.rate <= 0:
                raise ValueError("برای خط مستقیم، عمر مفید (یا نرخ) لازم است.")
            if self.method == METHOD_DB and self.rate <= 0:
                raise ValueError("برای مانده نزولی، نرخ لازم است.")
        elif self.prior_depreciation:
            raise ValueError("دارایی غیرمشمول نمی‌تواند ذخیره استهلاک داشته باشد.")
        if parse_jalali(self.purchase_date).year >= BASE_YEAR and self.prior_depreciation:
            raise ValueError("خرید از سال ۱۴۰۵ به بعد نمی‌تواند ذخیره پایان ۱۴۰۴ داشته باشد.")
        if self.custody_kind not in ("public", "person"):
            raise ValueError("وضعیت تحویل معتبر نیست.")
        self.custodian = (self.custodian or "").strip() if self.custody_kind == "person" else ""
        if self.custody_kind == "person" and not self.custodian:
            raise ValueError("نام تحویل‌گیرنده را وارد کنید.")
        if self.custody_date:
            self.custody_date = normalize_jalali(self.custody_date)
            if parse_jalali(self.custody_date) < parse_jalali(self.purchase_date):
                raise ValueError("تاریخ تحویل نمی‌تواند پیش از تاریخ خرید باشد.")
        if self.custody_kind == "person" and not self.custody_date:
            raise ValueError("تاریخ تحویل را وارد کنید.")
        seen = set()
        for entry in self.cost_entries:
            entry.entry_id = normalize_digits(entry.entry_id or "").strip()
            if not entry.entry_id or entry.entry_id in seen:
                raise ValueError("شناسه هزینه تکمیلی خالی یا تکراری است.")
            seen.add(entry.entry_id)
            layer = self.cost_asset(entry).validate()
            if parse_jalali(layer.purchase_date) < parse_jalali(self.purchase_date):
                raise ValueError("تاریخ هزینه تکمیلی نمی‌تواند پیش از خرید اولیه باشد.")
            entry.purchase_date = layer.purchase_date
        return self

    def effective_life(self):
        return self.useful_life if self.useful_life > 0 else 100.0 / self.rate

    def cost_asset(self, entry):
        return replace(self, title=entry.description, purchase_date=entry.purchase_date,
                       operation_date=entry.purchase_date, cost=entry.cost, salvage=entry.salvage,
                       prior_depreciation=entry.prior_depreciation, method=entry.method,
                       rate=entry.rate, useful_life=entry.useful_life, prior_months=entry.prior_months,
                       custody_kind="public", custodian="", custody_date="", cost_entries=[])


@dataclass
class DepreciationResult:
    asset_code: str
    fiscal_year: int
    months_active: int
    book_value_start: float
    depreciation: float
    accumulated_end: float
    book_value_end: float
    note: str = ""
    cost_total: float = 0.0
    salvage_total: float = 0.0
    accumulated_start: float = 0.0


def _calculate_layer(asset, fiscal_year, *, opening_year=BASE_YEAR - 1, opening_depreciation=None):
    if fiscal_year < BASE_YEAR or fiscal_year > 1600:
        raise ValueError("ادامه محاسبات فقط از سال ۱۴۰۵ تا ۱۶۰۰ قابل انجام است.")
    if parse_jalali(asset.purchase_date).year > fiscal_year:
        return DepreciationResult(asset.asset_code, fiscal_year, 0, 0, 0, 0, 0, "خرید در سال آینده")
    if fiscal_year <= opening_year:
        raise ValueError("سال محاسبه باید بعد از سال مانده افتتاحیه باشد.")
    accumulated = asset.prior_depreciation if opening_depreciation is None else opening_depreciation
    dep = 0.0
    note = ""
    for year in range(opening_year + 1, fiscal_year + 1):
        book_start = asset.cost - accumulated
        room = max(0.0, book_start - asset.salvage)
        months = active_months(asset.purchase_date, year) if asset.depreciable else 0
        if not asset.depreciable:
            dep, note = 0.0, "غیرمشمول استهلاک"
        elif not months:
            dep, note = 0.0, "شروع استهلاک از ماه بعد / سال بعد"
        elif not room:
            dep, note = 0.0, "به ارزش اسقاط رسیده"
        elif asset.method == METHOD_SL:
            dep = (asset.cost - asset.salvage) / asset.effective_life() * months / 12
            note = ""
        else:
            dep = book_start * asset.rate / 100 * months / 12
            note = ""
            if book_start - dep < DB_WRITEOFF_RATIO * asset.cost:
                dep, note = room, "قاعده ۱۰ درصد: کل مانده مستهلک شد"
        dep = min(round_rial(dep), room)
        accumulated += dep
    return DepreciationResult(asset.asset_code, fiscal_year, months, book_start, dep,
                              accumulated, asset.cost - accumulated, note, asset.cost,
                              asset.salvage, accumulated - dep)


def calculate_details(asset, fiscal_year):
    asset.validate()
    # Layers acquired in a later year are not part of this year at all; they must not
    # contribute an amount, a month count or a note to the current year's result.
    return [("خرید اولیه", _calculate_layer(asset, fiscal_year))] + [
        (entry.description, _calculate_layer(asset.cost_asset(entry), fiscal_year))
        for entry in asset.cost_entries
        if parse_jalali(entry.purchase_date).year <= fiscal_year]


def calculate(asset: Asset, fiscal_year: int) -> DepreciationResult:
    results = [result for _, result in calculate_details(asset, fiscal_year)]
    return aggregate_results(asset.asset_code, fiscal_year, results)


def aggregate_results(asset_code, fiscal_year, results):
    note = "؛ ".join(dict.fromkeys(r.note for r in results if r.note))
    if len(results) > 1:
        note = f"{len(results)} مرحله هزینه؛ " + note
    return DepreciationResult(asset_code, fiscal_year, max(r.months_active for r in results),
        sum(r.book_value_start for r in results), sum(r.depreciation for r in results),
        sum(r.accumulated_end for r in results), sum(r.book_value_end for r in results), note,
        sum(r.cost_total for r in results), sum(r.salvage_total for r in results),
        sum(r.accumulated_start for r in results))


def calculate_many(assets, fiscal_year):
    out = []
    for asset in assets:
        try:
            out.append((asset, calculate(asset, fiscal_year)))
        except ValueError:
            out.append((asset, None))
    return out
