"""ورودی/خروجی Excel و CSV با نگاشت منعطف ستون‌ها."""
from __future__ import annotations

import math
import hashlib
import numbers
import re
from dataclasses import dataclass, field, replace
from pathlib import Path
from openpyxl import Workbook
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.comments import Comment

import pandas as pd
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from core.depreciation import METHOD_DB, METHOD_LABELS, METHOD_SL, Asset, CostEntry, DepreciationResult
from core.asset_catalog import ASSET_CLASSES, ASSET_GROUPS, class_label, group_label
from core.jalali_util import normalize_digits
from core.presentation import DECIMAL_FORMAT, FONT_FAMILY, INTEGER_FORMAT, MONEY_FORMAT, fa_text


class ImportFormatError(Exception):
    """فایل ورودی ساختار قابل‌قبول ندارد."""


# Keep the accounting export's spelling, whitespace and column order.
ACCOUNTING_HEADERS = ["نرخ استهلاك", "مدت سال استهلاک", "مدت به ماه ", "تاريخ خريد",
    "ذخیره استهلاک", "قیمت خرید", "نام حساب كل", "شماره اموال", "کد حساب ذخیره", " حساب ", "رديف"]


def _norm(s) -> str:
    s = normalize_digits(s).strip().lower()
    s = s.replace("ي", "ی").replace("ك", "ک").replace("\u200c", " ")
    return re.sub(r"[\s_\-.]+", "", s)


# نام استاندارد -> نام‌های رایج در خروجی نرم‌افزارهای مختلف
COLUMN_ALIASES: dict[str, list[str]] = {
    "asset_code": ["شناسه ورود", "شناسه ورود دارایی", "کد دارایی", "کد اموال", "کد مال", "شماره دارایی", "کد",
                   "asset_code", "asset code", "asset_id", "code"],
    "title": ["شرح", "نام مال", "نام دارایی", "عنوان", "شرح دارایی", "نام حساب کل", "title", "name", "description"],
    "purchase_date": ["تاریخ خرید", "تاریخ تحصیل", "تاریخ اکتساب", "purchase_date", "purchase date"],
    "operation_date": ["تاریخ بهره برداری", "تاریخ بهره‌برداری", "تاریخ شروع بهره برداری",
                       "operation_date", "in_service_date", "service_date"],
    "cost": ["بهای تمام شده", "بهای تمام‌شده", "بهای تمام شده اولیه", "مبلغ خرید", "بهای خرید",
             "قیمت خرید", "مبلغ هزینه", "cost_basis", "cost", "purchase_price", "price"],
    "salvage": ["ارزش اسقاط", "salvage", "salvage_value", "residual_value"],
    "prior_depreciation": ["استهلاک انباشته", "استهلاک قبلی", "استهلاک انباشته قبلی",
                           "استهلاک انباشته دوره های قبل", "استهلاک دوره های قبل",
                           "ذخیره استهلاک", "ذخیره پایان 1404", "prior_depreciation", "accumulated_depreciation"],
    "method": ["روش استهلاک", "روش", "method", "depreciation_method"],
    "rate": ["نرخ", "نرخ استهلاک", "درصد", "درصد استهلاک", "rate", "depreciation_rate"],
    "useful_life": ["عمر مفید", "عمر مفید (سال)", "عمر", "مدت استفاده", "مدت سال استهلاک", "useful_life", "life"],
    "tag_number": ["شماره اموال", "شماره برچسب", "tag_number"],
    "asset_group": ["گروه دارایی", "گروه", "asset_group"],
    "asset_class": ["سرفصل", "سرفصل اموال"],
    "account_code": ["حساب", "کد حساب", "شماره حساب", "account_code"],
    "account_name": ["نام حساب", "account_name"],
    "reserve_account_code": ["کد حساب ذخیره", "reserve_account_code"],
    "prior_months": ["مدت به ماه", "ماه های استهلاک قبلی", "prior_months"],
    "custody_kind": ["وضعیت تحویل", "custody_kind"],
    "custodian": ["تحویل گیرنده", "نام تحویل گیرنده", "custodian"],
    "custody_date": ["تاریخ تحویل", "custody_date"],
}
_LOOKUP = {_norm(alias): key for key, aliases in COLUMN_ALIASES.items() for alias in aliases}

_SL_NAMES = {_norm(x) for x in ["sl", "straight", "straight line", "straight-line", "خط مستقیم", "مستقیم", "خطی"]}
_DB_NAMES = {_norm(x) for x in ["db", "declining", "declining balance", "declining-balance",
                                "مانده نزولی", "نزولی", "کاهشی"]}


@dataclass
class ImportResult:
    assets: list[Asset] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    total_rows: int = 0
    asset_rows: dict[str, int] = field(default_factory=dict)
    row_payloads: dict[int, dict] = field(default_factory=dict)
    row_errors: dict[int, str] = field(default_factory=dict)
    cost_payloads: dict[int, dict] = field(default_factory=dict)
    cost_errors: dict[int, str] = field(default_factory=dict)
    source_digest: str = ''
    source_name: str = ''


COST_FIELDS = {'parent_code': 'شناسه ورود دارایی مادر', 'entry_id': 'شناسه هزینه',
    'title': 'شرح هزینه', 'purchase_date': 'تاریخ خرید', 'cost': 'مبلغ هزینه',
    'prior_depreciation': 'ذخیره استهلاک', 'useful_life': 'مدت سال استهلاک',
    'rate': 'نرخ استهلاک', 'prior_months': 'مدت به ماه', 'method': 'روش استهلاک', 'salvage': 'ارزش اسقاط'}


def _row_payload(row, columns, *, accounting=False, kind='asset', choices=None):
    fields = {key: _text(row[column]) for key, column in columns.items()}
    # Preserve the source cell text while retaining valid datetime inputs for editing.
    from datetime import date
    from core.jalali_util import normalize_jalali
    for key, column in columns.items():
        if key.endswith('date') and isinstance(row[column], date):
            try:
                fields[key] = normalize_jalali(row[column])
            except ValueError:
                pass  # Keep invalid dates available for correction without aborting the upload.
    return {'kind': kind, 'accounting': accounting,
            'raw': {str(column): _text(value) for column, value in row.items()},
            'fields': fields, 'choices': dict(choices or {})}


# ------------------------------------------------------------------ ورودی
def _blank(v) -> bool:
    if v is None:
        return True
    if isinstance(v, str):
        return not v.strip()
    try:
        return bool(pd.isna(v))
    except (TypeError, ValueError):
        return False


def _num(v, label: str, default: float = 0.0) -> float:
    if _blank(v):
        return default
    if isinstance(v, numbers.Real) and not isinstance(v, bool):
        return float(v)
    s = normalize_digits(v)
    for ch in (",", "٬", "،", " ", "%", "\u00a0"):
        s = s.replace(ch, "")
    if s in ("", "-"):
        return default
    try:
        return float(s)
    except ValueError:
        raise ValueError(f"مقدار عددی نامعتبر در «{label}»: {v!r}") from None


def _code(v) -> str:
    if isinstance(v, numbers.Real) and not isinstance(v, bool) and not math.isnan(float(v)) \
            and float(v).is_integer():
        return str(int(v))
    return str(v).strip()


def _method(v) -> str:
    if _blank(v):
        return METHOD_SL
    key = _norm(v)
    if key in _SL_NAMES:
        return METHOD_SL
    if key in _DB_NAMES:
        return METHOD_DB
    raise ValueError(f"روش استهلاک ناشناخته: {v!r}")


def _rate(value):
    rate = _num(value, "نرخ")
    return rate * 100 if 0 < rate < 1 else rate


def _read_table(path: Path, sheet=0) -> pd.DataFrame:
    if path.suffix.lower() == ".csv":
        last: Exception | None = None
        for enc in ("utf-8-sig", "utf-8", "cp1256"):
            try:
                return pd.read_csv(path, dtype=object, encoding=enc)
            except UnicodeDecodeError as e:
                last = e
        raise ImportFormatError(f"رمزگذاری فایل CSV شناسایی نشد: {last}")
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        return pd.read_excel(path, dtype=object, engine="openpyxl", sheet_name=sheet)
    raise ImportFormatError("فقط فایل‌های xlsx، xlsm و csv پشتیبانی می‌شوند.")


def _accounting_format(df):
    keys = {_LOOKUP.get(_norm(c)) for c in df.columns}
    if 'asset_code' in keys:
        return False
    # Missing or wholly empty columns must not disguise accounting input as a legacy file.
    return {'account_code', 'title'} <= keys or len(
        {_norm(c) for c in df.columns} & {_norm(c) for c in ACCOUNTING_HEADERS}) >= 8


def _accounting_account(value):
    if _blank(value):
        raise ValueError("حساب خالی است؛ برای ورود فایل ۱۱ ستونی، کد حساب ثابت و یکتای هر دارایی لازم است.")
    return normalize_digits(_code(value)).strip()


def find_accounting_asset(db, account):
    """Match both previous accounting imports and uniquely coded manual assets."""
    codes = {row[0] for row in db.conn.execute(
        'SELECT asset_code FROM assets WHERE account_code=?', (account,))}
    generated = db.get_asset('ACC:' + account)
    if generated:
        if generated.account_code != account:
            raise ImportFormatError('شناسه خودکار این حساب با دارایی دیگری تعارض دارد؛ کد حساب را بررسی کنید.')
        codes.add(generated.asset_code)
    if len(codes) > 1:
        raise ImportFormatError(f'حساب «{account}» در بانک برای چند دارایی ثبت شده است؛ تطبیق خودکار ممکن نیست.')
    return db.get_asset(next(iter(codes))) if codes else None


def accounting_preview(path, existing_lookup=None):
    """Preview identifiable rows; the import result reports every rejected row."""
    path = Path(path)
    df = _read_table(path)
    if not _accounting_format(df):
        return None
    columns = {_LOOKUP[_norm(c)]: c for c in df.columns if _norm(c) in _LOOKUP}
    rows, seen = [], set()
    for index, (_, row) in enumerate(df.iterrows(), 2):
        if all(_blank(v) for v in row.values):
            continue
        try:
            account = _accounting_account(row[columns['account_code']] if 'account_code' in columns else None)
            if account in seen:
                raise ValueError(f"حساب «{account}» تکراری است؛ هر دارایی باید حساب یکتای خودش را داشته باشد.")
            seen.add(account)
            rows.append({'account': account, 'title': _text(row[columns['title']]) if 'title' in columns else '',
                         'rate': _text(row[columns['rate']]) if 'rate' in columns else '',
                         'life': _text(row[columns['useful_life']]) if 'useful_life' in columns else '',
                         'existing': existing_lookup(account) if existing_lookup else None})
        except (ValueError, ImportFormatError):
            continue
    return rows


def import_assets(path: str | Path, *, existing_lookup=None, accounting_choices=None) -> ImportResult:
    path = Path(path)
    with path.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    sheets = []
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        with pd.ExcelFile(path, engine="openpyxl") as book:
            sheets = book.sheet_names
    df = _read_table(path, "دارایی‌ها" if "دارایی‌ها" in sheets else 0)
    result = import_frame(df, existing_lookup=existing_lookup, accounting_choices=accounting_choices)
    if "هزینه‌های تکمیلی" in sheets:
        _import_costs(_read_table(path, "هزینه‌های تکمیلی"), result)
    with path.open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != digest:
            raise ImportFormatError('فایل هنگام خواندن تغییر کرده است؛ دوباره آن را انتخاب کنید.')
    result.source_digest, result.source_name = digest, path.name
    return result


def import_frame(df, *, existing_lookup=None, accounting_choices=None) -> ImportResult:
    """Parse spreadsheet rows using the same rules for uploads and draft completion."""
    colmap: dict[str, object] = {}
    for col in df.columns:
        key = _LOOKUP.get(_norm(col))
        if key and key not in colmap:
            colmap[key] = col

    missing = []
    accounting = _accounting_format(df)
    if "asset_code" not in colmap and not accounting:
        missing.append("شناسه ورود دارایی")
    if "cost" not in colmap:
        missing.append("بهای تمام‌شده")
    if "purchase_date" not in colmap and "operation_date" not in colmap:
        missing.append("تاریخ خرید یا بهره‌برداری")
    result = ImportResult()
    seen: set[str] = set()
    seen_tags: set[str] = set()
    seen_accounts: set[str] = set()
    for pos, (_, row) in enumerate(df.iterrows()):
        line = pos + 2  # ردیف ۱ سرستون است
        get = lambda k: row[colmap[k]] if k in colmap else None  # noqa: E731
        if all(_blank(v) for v in row.values):
            continue
        result.total_rows += 1
        account_text = normalize_digits(_text(get('account_code')))
        result.row_payloads[line] = _row_payload(row, colmap, accounting=accounting,
            choices=(accounting_choices or {}).get(account_text, {}))
        try:
            if missing:
                raise ValueError("ستون‌های ضروری یافت نشد: " + "، ".join(missing))
            account = _accounting_account(get('account_code')) if accounting else ''
            if accounting and account in seen_accounts:
                raise ValueError(f"حساب «{account}» در فایل تکراری است؛ هر دارایی باید حساب یکتا داشته باشد.")
            existing = existing_lookup(account) if accounting and existing_lookup else None
            choices = (accounting_choices or {}).get(account, {}) if accounting else {}
            if not accounting and _blank(get("asset_code")):
                raise ValueError("شناسه ورود دارایی خالی است؛ این شناسه با شماره برچسب متفاوت است.")
            blank_required = []
            if _blank(get('title')):
                blank_required.append('شرح دارایی')
            if _blank(get('purchase_date')):
                blank_required.append('تاریخ خرید')
            if _blank(get('cost')):
                blank_required.append('قیمت خرید')
            if blank_required:
                raise ValueError('اطلاعات ضروری خالی است: ' + '، '.join(blank_required))
            rate = _rate(get("rate"))
            group = choices.get('group', existing.asset_group if existing else _group(get("asset_group")))
            if not _blank(get("asset_class")) and _norm(get("asset_class")) != _norm(class_label(group)):
                raise ValueError("سرفصل و گروه دارایی با هم سازگار نیستند.")
            kind = _custody_kind(get("custody_kind"), get("custodian"))
            asset = Asset(
                asset_code=(existing.asset_code if existing else 'ACC:' + account) if accounting else _code(get("asset_code")),
                title="" if _blank(get("title")) else str(get("title")),
                purchase_date="" if _blank(get("purchase_date")) else get("purchase_date"),
                operation_date="" if _blank(get("operation_date")) else get("operation_date"),
                cost=_num(get("cost"), "بهای تمام‌شده"),
                salvage=_num(get("salvage"), "ارزش اسقاط"),
                prior_depreciation=_num(get("prior_depreciation"), "استهلاک انباشته"),
                method=choices.get('method', existing.method if existing else _method(get("method"))),
                rate=rate,
                useful_life=_num(get("useful_life"), "عمر مفید"),
                asset_group=group,
                tag_number=_text(get("tag_number")), account_code=_text(get("account_code")),
                account_name=_text(get("account_name")), reserve_account_code=_text(get("reserve_account_code")),
                prior_months=_num(get("prior_months"), "مدت به ماه"),
                custody_kind=kind, custodian=_text(get("custodian")), custody_date=_text(get("custody_date")),
            )
            if accounting and existing:
                # Fields absent from the 11-column export belong to the application.
                asset = replace(existing, title=asset.title, purchase_date=asset.purchase_date,
                    cost=asset.cost, prior_depreciation=asset.prior_depreciation,
                    rate=asset.rate, useful_life=asset.useful_life, prior_months=asset.prior_months,
                    account_code=account, reserve_account_code=asset.reserve_account_code,
                    tag_number=asset.tag_number or existing.tag_number,
                    asset_group=group, method=asset.method)
            asset.validate()
            if not asset.title:
                raise ValueError("شرح دارایی خالی است.")
            if asset.asset_code in seen:
                raise ValueError(f"کد اموال «{asset.asset_code}» در فایل تکراری است.")
            if asset.tag_number and asset.tag_number in seen_tags:
                raise ValueError("شماره برچسب در فایل تکراری است.")
            seen.add(asset.asset_code)
            if accounting:
                seen_accounts.add(account)
            if asset.tag_number:
                seen_tags.add(asset.tag_number)
            result.assets.append(asset)
            result.asset_rows[asset.asset_code] = line
        except (ValueError, ImportFormatError) as e:
            result.errors.append(f"سطر {line}: {e}")
            result.row_errors[line] = str(e)
    return result


def _text(value):
    return "" if _blank(value) else _code(value)


def export_import_errors(path, errors):
    """Save the complete issue list, including the original worksheet row numbers."""
    book = Workbook()
    sheet = book.active
    sheet.title = 'اشکالات ورود'
    sheet.sheet_view.rightToLeft = True
    sheet.freeze_panes = 'A2'
    sheet.column_dimensions['A'].width = 115
    sheet.append(['شماره سطر فایل و شرح اشکال'])
    for message in errors:
        sheet.append([fa_text(message)])
        sheet.cell(sheet.max_row, 1).data_type = 's'
    for row in sheet:
        for cell in row:
            cell.font = Font(name=FONT_FAMILY, size=13, bold=cell.row == 1)
            cell.alignment = Alignment(horizontal='right', vertical='center', wrap_text=True)
        sheet.row_dimensions[row[0].row].height = 44
    sheet['A1'].fill = PatternFill('solid', fgColor='1F4E78')
    sheet['A1'].font = Font(name=FONT_FAMILY, size=13, bold=True, color='FFFFFF')
    sheet.auto_filter.ref = sheet.dimensions
    book.save(path)
    book.close()


def _group(value):
    if _blank(value):
        return "unclassified"
    key = _norm(value)
    for group, (_, label, _) in ASSET_GROUPS.items():
        if key in (_norm(group), _norm(label)):
            return group
    raise ValueError(f"گروه دارایی ناشناخته: {value}")


def _custody_kind(value, person):
    key = _norm(value) if not _blank(value) else ""
    if key in ("عمومی", "public"):
        if not _blank(person) and _norm(person) != "عمومی":
            raise ValueError("برای اموال عمومی، نام شخص باید خالی باشد.")
        return "public"
    if key in ("شخص", "شخصی", "تحویلبهشخص", "person"):
        return "person"
    if not key:
        return "public" if _blank(person) or _norm(person) == "عمومی" else "person"
    raise ValueError("وضعیت تحویل باید عمومی یا شخص باشد.")


def _import_costs(df, result):
    parents = {asset.asset_code: asset for asset in result.assets}
    columns = {_norm(col): col for col in df.columns}
    def get(row, label):
        return row[columns[_norm(label)]] if _norm(label) in columns else None
    for pos, (_, row) in enumerate(df.iterrows()):
        if all(_blank(v) for v in row.values):
            continue
        field_columns = {key: columns[_norm(label)] for key, label in COST_FIELDS.items() if _norm(label) in columns}
        result.cost_payloads[pos + 2] = _row_payload(row, field_columns, kind='cost')
        try:
            code = normalize_digits(_text(get(row, "شناسه ورود دارایی مادر")))
            parent = parents.get(code)
            if parent is None:
                raise ValueError("شناسه دارایی مادر در شیت دارایی‌ها یافت نشد.")
            entry = CostEntry(
                entry_id=normalize_digits(_text(get(row, "شناسه هزینه"))),
                description=_text(get(row, "شرح هزینه")), purchase_date=_text(get(row, "تاریخ خرید")),
                cost=_num(get(row, "مبلغ هزینه"), "مبلغ هزینه"),
                salvage=_num(get(row, "ارزش اسقاط"), "ارزش اسقاط"),
                prior_depreciation=_num(get(row, "ذخیره استهلاک"), "ذخیره استهلاک"),
                method=_method(get(row, "روش استهلاک")), rate=_rate(get(row, "نرخ استهلاک")),
                useful_life=_num(get(row, "مدت سال استهلاک"), "عمر مفید"),
                prior_months=_num(get(row, "مدت به ماه"), "مدت به ماه"))
            if not entry.description.strip():
                raise ValueError("شرح هزینه خالی است.")
            parent.cost_entries.append(entry)
            try:
                parent.validate()
            except ValueError:
                parent.cost_entries.pop()
                raise
        except ValueError as error:
            result.errors.append(f"هزینه‌های تکمیلی، سطر {pos + 2}: {error}")
            result.cost_errors[pos + 2] = str(error)


# ------------------------------------------------------------------ خروجی
EXPORT_COLUMNS = [
    ("شناسه ورود", "no"), ("شرح", "no"), ("تاریخ خرید", "no"), ("تاریخ بهره‌برداری", "no"),
    ("بهای تمام‌شده", "money"), ("ارزش اسقاط", "money"), ("استهلاک انباشته ابتدای دوره", "money"),
    ("ارزش دفتری پیش از استهلاک سال", "money"), ("روش استهلاک", "no"), ("نرخ (٪)", "rate"),
    ("عمر مفید (سال)", "rate"), ("ماه‌های مشمول", "int"), ("استهلاک سال مالی", "money"),
    ("استهلاک انباشته پایان دوره", "money"), ("ارزش دفتری پایان دوره", "money"), ("توضیح", "no"),
    ("شماره برچسب", "no"), ("سرفصل", "no"), ("گروه دارایی", "no"),
    ("کد حساب دارایی", "no"), ("نام حساب", "no"), ("کد حساب ذخیره", "no"),
    ("تحویل‌گیرنده فعلی", "no"), ("تاریخ آخرین تحویل", "no"), ("ماه‌های استهلاک تا پایان ۱۴۰۴", "int"),
]
_MONEY_IDX = [i for i, (_, kind) in enumerate(EXPORT_COLUMNS) if kind == "money"]


def _export_row(asset: Asset, res: DepreciationResult | None) -> list:
    sl = asset.method == METHOD_SL
    life = asset.useful_life if asset.useful_life > 0 else 100 / asset.rate if asset.rate > 0 else None
    return [
        asset.asset_code, asset.title, asset.purchase_date, asset.operation_date,
        res.cost_total if res else asset.cost, res.salvage_total if res else asset.salvage,
        res.accumulated_start if res else asset.prior_depreciation,
        res.book_value_start if res else None,
        METHOD_LABELS.get(asset.method, asset.method) if asset.depreciable else "غیرمشمول استهلاک",
        None if sl or not asset.depreciable else asset.rate,
        life if sl and asset.depreciable else None,
        res.months_active if res else None,
        res.depreciation if res else None,
        res.accumulated_end if res else None,
        res.book_value_end if res else None,
        res.note if res else "خطا در محاسبه",
        asset.tag_number, class_label(asset.asset_group), group_label(asset.asset_group),
        asset.account_code, asset.account_name, asset.reserve_account_code,
        asset.custodian if asset.custody_kind == "person" else "عمومی", asset.custody_date,
        asset.prior_months,
    ]


def export_assets(path: str | Path, rows: list[tuple[Asset, DepreciationResult | None]],
                  fiscal_year: int | None = None) -> None:
    """خروجی Excel با سرستون‌های مرتب، فرمت پولی، راست‌به‌چپ و ردیف جمع."""
    headers = [h for h, _ in EXPORT_COLUMNS]
    values = [[fa_text(v) if isinstance(v, str) else v for v in _export_row(a, r)] for a, r in rows]
    df = pd.DataFrame(values, columns=headers)
    sheet = fa_text(f"استهلاک {fiscal_year}") if fiscal_year else "استهلاک"

    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name=sheet)
        ws = writer.sheets[sheet]
        ws.sheet_view.rightToLeft = True
        ws.freeze_panes = "B2"

        thin = Side(style="thin", color="B7B7B7")
        border = Border(left=thin, right=thin, top=thin, bottom=thin)
        head_fill = PatternFill("solid", fgColor="1F4E78")
        for c in ws[1]:
            c.font = Font(name=FONT_FAMILY, size=13, bold=True, color="FFFFFF")
            c.fill = head_fill
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            c.border = border
        ws.row_dimensions[1].height = 48

        n = len(df)
        for r in range(2, n + 2):
            for i, (_, kind) in enumerate(EXPORT_COLUMNS, start=1):
                cell = ws.cell(row=r, column=i)
                cell.font = Font(name=FONT_FAMILY, size=13)
                if isinstance(cell.value, str):
                    cell.data_type = "s"
                cell.border = border
                if kind == "money":
                    cell.number_format = MONEY_FORMAT
                elif kind == "rate":
                    cell.number_format = DECIMAL_FORMAT
                elif kind == "int":
                    cell.number_format = INTEGER_FORMAT
                if kind != "no":
                    cell.alignment = Alignment(horizontal="center")
            ws.row_dimensions[r].height = 28

        if n:
            tr = n + 2
            ws.cell(row=tr, column=1, value="جمع")
            for i in _MONEY_IDX:
                letter = get_column_letter(i + 1)
                ws.cell(row=tr, column=i + 1, value=f"=SUM({letter}2:{letter}{n + 1})").number_format = MONEY_FORMAT
            for i in range(1, len(EXPORT_COLUMNS) + 1):
                c = ws.cell(row=tr, column=i)
                c.font = Font(name=FONT_FAMILY, size=13, bold=True)
                c.border = border
                c.fill = PatternFill("solid", fgColor="DDEBF7")

        for i, h in enumerate(headers, start=1):
            longest = max([len(str(h))] + [len(f"{v:,.0f}" if isinstance(v, float) else str(v))
                                           for v in df.iloc[:, i - 1].dropna()] or [0])
            ws.column_dimensions[get_column_letter(i)].width = min(max(12, longest + 4), 42)


def export_template(path: str | Path, *, legacy=False) -> None:
    """قالب تک‌شیتی ۱۱ ستونی؛ قالب چندشیتی قدیمی نیز برای سازگاری قابل ساخت است."""
    wb = Workbook()
    assets = wb.active
    assets.title = "دارایی‌ها"
    asset_headers = ["نرخ استهلاک", "مدت سال استهلاک", "مدت به ماه", "تاریخ خرید",
        "ذخیره استهلاک", "قیمت خرید", "نام حساب کل", "شماره اموال", "کد حساب ذخیره", "حساب", "ردیف",
        "شناسه ورود", "سرفصل", "گروه دارایی", "نام حساب", "وضعیت تحویل", "تحویل‌گیرنده", "تاریخ تحویل",
        "روش استهلاک", "ارزش اسقاط"]
    costs = wb.create_sheet("هزینه‌های تکمیلی")
    cost_headers = ["شناسه ورود دارایی مادر", "شناسه هزینه", "شرح هزینه", "تاریخ خرید", "مبلغ هزینه",
        "ذخیره استهلاک", "مدت سال استهلاک", "نرخ استهلاک", "مدت به ماه", "روش استهلاک", "ارزش اسقاط"]

    def setup(ws, headers, money_cols, number_cols):
        ws.append(headers)
        ws.sheet_view.rightToLeft = True
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}501"
        for c, header in enumerate(headers, 1):
            cell = ws.cell(1, c)
            cell.font = Font(name=FONT_FAMILY, size=13, bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="1F4E78")
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            ws.column_dimensions[get_column_letter(c)].width = 25 if c != 7 else 38
            for r in range(2, 502):
                cell = ws.cell(r, c)
                cell.font = Font(name=FONT_FAMILY, size=13)
                cell.alignment = Alignment(horizontal="center", vertical="center")
                cell.number_format = MONEY_FORMAT if c in money_cols else DECIMAL_FORMAT if c in number_cols else "@"
        ws.row_dimensions[1].height = 52

    def dropdown(ws, column, labels):
        dv = DataValidation(type="list", formula1='"' + ",".join(labels) + '"', allow_blank=True)
        dv.errorTitle = "مقدار نامعتبر"
        dv.error = "یکی از گزینه‌های فهرست را انتخاب کنید."
        dv.showErrorMessage = True
        ws.add_data_validation(dv)
        dv.add(f"{column}2:{column}10000")

    setup(assets, asset_headers, {5, 6, 20}, {1, 2, 3, 11})
    setup(costs, cost_headers, {5, 6, 11}, {7, 8, 9})
    dropdown(assets, "M", list(ASSET_CLASSES.values()))
    dropdown(assets, "N", [v[1] for k, v in ASSET_GROUPS.items() if k != "unclassified"])
    dropdown(assets, "P", ["عمومی", "شخص"])
    dropdown(assets, "S", list(METHOD_LABELS.values()))
    dropdown(costs, "J", list(METHOD_LABELS.values()))
    notes = {
        "C1": "تعداد ماه‌های استهلاک محاسبه‌شده تا پایان ۱۴۰۴؛ عمر مفید نیست.",
        "D1": "تاریخ کامل شمسی مانند ۱۴۰۴/۰۲/۱۵؛ ملاک قاعده پانزدهم تاریخ خرید است.",
        "E1": "ذخیره قطعی پایان ۱۴۰۴ فقط برای خریدهای قبل از ۱۴۰۵.",
        "G1": "در نمونه ارسالی این ستون شرح دارایی است؛ نام حساب در ستون جدا ثبت می‌شود.",
        "H1": "شماره برچسب دستی مانند 2/222222؛ می‌تواند فعلاً خالی باشد. قالب این ستون متن است.",
        "L1": "شناسه یکتای ورود مثل A001؛ الزامی و ثابت، مستقل از شماره برچسب.",
    }
    for address, note in notes.items():
        assets[address].comment = Comment(note, "سمین افزار")
    guide = wb.create_sheet("راهنما")
    guide.sheet_view.rightToLeft = True
    guide.column_dimensions["A"].width = 120
    instructions = [
        "قالب ورود اموال نسخه ۱٫۲ — شیت‌های ورود عمداً خالی هستند؛ مثال‌ها را وارد نکنید.",
        "۱۱ ستون اول شیت دارایی‌ها با نمونه ارسالی شما هم‌ترتیب است. «نام حساب کل» به شرح دارایی نگاشت می‌شود.",
        "برای هر دارایی یک شناسه ورود ثابت مانند A001 وارد کنید. ردیف فقط شماره ردیف است و شناسه محسوب نمی‌شود.",
        "شماره اموال همان برچسب دستی مثل 2/222222 است؛ خالی مجاز، ولی مقدار تکراری مجاز نیست.",
        "تمام تاریخ‌ها کامل و شمسی مانند ۱۴۰۴/۰۲/۱۵ باشند. ستون‌های تاریخ و کد و برچسب قالب متن دارند.",
        "ذخیره استهلاک هر خرید یا هزینه، مانده قطعی پایان ۱۴۰۴ است. محاسبات جدید از ۱۴۰۵/۰۱/۰۱ شروع می‌شود.",
        "مدت به ماه، تعداد ماه‌های محاسبه‌شده قبلی است؛ در خط مستقیم عمر مفید به سال بر نرخ مقدم است.",
        "قاعده ماهانه: خرید تا روز ۱۵ از اول همان ماه؛ خرید از روز ۱۶ از اول ماه بعد.",
        "زمین و امتیازات و حقوق غیرمشمول‌اند؛ ذخیره استهلاکشان صفر باشد و عمر مفید لازم نیست.",
        "سرفصل و گروه را از فهرست انتخاب کنید؛ نام و کد حساب دارایی و کد حساب ذخیره در ستون‌های جدا ثبت می‌شوند.",
        "برای عمومی، وضعیت عمومی و نام شخص خالی؛ برای شخص، نام تحویل‌گیرنده و تاریخ تحویل لازم است.",
        "هر هزینه تکمیلی در شیت دوم با شناسه دارایی مادر و شناسه هزینه یکتا برای همان دارایی ثبت شود.",
        "هر هزینه تکمیلی تاریخ، عمر مفید و ذخیره پایان ۱۴۰۴ جدا دارد. مبلغ اولیه دارایی را با مجموع هزینه‌ها جایگزین نکنید.",
        "در ورود مجدد، همان شناسه‌های دارایی و هزینه را حفظ کنید تا داده تکراری ساخته نشود.",
        "ردیف جمع و ردیف ناقص را در شیت‌های ورود قرار ندهید؛ فایل دارای خطا قبل از ورود باید اصلاح شود.",
        "مثال صرفاً برای راهنما: A001، ساختمان، خرید ۱۴۰۲/۰۱/۱۰؛ هزینه C01 برای A001 با تاریخ ۱۴۰۴/۰۶/۲۰.",
    ]
    for r, note in enumerate(instructions, 1):
        cell = guide.cell(r, 1, note)
        cell.font = Font(name=FONT_FAMILY, size=14, bold=r == 1)
        cell.alignment = Alignment(horizontal="right", vertical="center", wrap_text=True)
        guide.row_dimensions[r].height = 48
    if not legacy:
        del wb['راهنما']
        del wb['هزینه‌های تکمیلی']
        assets.delete_cols(12, 9)
        for letter in 'LMNOPQRST':
            if letter in assets.column_dimensions:
                del assets.column_dimensions[letter]
        assets.data_validations.dataValidation.clear()
        assets.auto_filter.ref = 'A1:K501'
        for column, header in enumerate(ACCOUNTING_HEADERS, 1):
            assets.cell(1, column, header)
        assets['G1'].comment = Comment('این ستون شرح دارایی در فایل حسابداری است.', 'سمین افزار')
        assets['J1'].comment = Comment(
            'کد ثابت و یکتای هر دارایی؛ مبنای شناسایی ورود مجدد است. خالی یا تکراری مجاز نیست. '
            'گروه و روش استهلاک پیش از ورود در برنامه انتخاب می‌شوند.', 'سمین افزار')
        assets['K1'].comment = Comment('شماره ردیف فقط برای ترتیب فایل است؛ مبنای شناسایی دارایی نیست.', 'سمین افزار')
        assets.column_dimensions['G'].width = 48
    wb.save(path)
    wb.close()
