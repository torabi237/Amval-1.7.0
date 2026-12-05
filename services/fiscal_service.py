"""Immutable fiscal snapshots and per-cost-layer carry-forward of closed balances."""
from dataclasses import asdict, replace
from datetime import datetime, timezone
import json
import math
import jdatetime

from core.depreciation import (Asset, CostEntry, DepreciationResult, BASE_YEAR,
                              DB_WRITEOFF_RATIO, _calculate_layer, aggregate_results)
from core.product import VERSION
from core.jalali_util import parse_jalali

BASELINE_YEAR = BASE_YEAR - 1
FORMULA_VERSION = 'monthly-15-v1'

PERIOD_COLUMNS = {'fiscal_year', 'kind', 'closed_at', 'closed_by', 'app_version',
                  'formula_version', 'policy_json', 'asset_count', 'total_cost',
                  'total_depreciation', 'total_accumulated', 'total_book_value'}
ASSET_COLUMNS = {'fiscal_year', 'asset_code', 'asset_json', 'result_json', 'values_json'}
LAYER_COLUMNS = {'fiscal_year', 'asset_code', 'layer_key', 'input_json', 'result_json'}

SCHEMA = (
    "CREATE TABLE IF NOT EXISTS fiscal_periods (fiscal_year INTEGER PRIMARY KEY, "
    "kind TEXT NOT NULL CHECK(kind IN ('baseline','annual')), "
    "closed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, closed_by TEXT NOT NULL, "
    "app_version TEXT NOT NULL, formula_version TEXT NOT NULL, policy_json TEXT NOT NULL, "
    "asset_count INTEGER NOT NULL DEFAULT 0, total_cost REAL NOT NULL DEFAULT 0, "
    "total_depreciation REAL NOT NULL DEFAULT 0, total_accumulated REAL NOT NULL DEFAULT 0, "
    "total_book_value REAL NOT NULL DEFAULT 0)",
    "CREATE TABLE IF NOT EXISTS fiscal_assets (fiscal_year INTEGER NOT NULL REFERENCES fiscal_periods(fiscal_year), "
    "asset_code TEXT NOT NULL, asset_json TEXT NOT NULL, result_json TEXT NOT NULL, values_json TEXT NOT NULL, "
    "PRIMARY KEY(fiscal_year,asset_code))",
    "CREATE TABLE IF NOT EXISTS fiscal_layers (fiscal_year INTEGER NOT NULL REFERENCES fiscal_periods(fiscal_year), "
    "asset_code TEXT NOT NULL, layer_key TEXT NOT NULL, input_json TEXT NOT NULL, result_json TEXT NOT NULL, "
    "PRIMARY KEY(fiscal_year,asset_code,layer_key))",
    "CREATE INDEX IF NOT EXISTS fiscal_asset_history ON fiscal_assets(asset_code,fiscal_year)",
    "CREATE INDEX IF NOT EXISTS fiscal_layer_history ON fiscal_layers(asset_code,layer_key,fiscal_year)",
)


class FiscalError(ValueError):
    pass


def dumps(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def closed_at_label(value):
    local = datetime.fromisoformat(value).replace(tzinfo=timezone.utc).astimezone()
    return jdatetime.datetime.fromgregorian(datetime=local.replace(tzinfo=None)).strftime('%Y/%m/%d %H:%M:%S')


def asset_from_json(text):
    values = json.loads(text)
    values['cost_entries'] = [CostEntry(**entry) for entry in values.get('cost_entries', [])]
    return Asset(**values)


def period(connection, year):
    row = connection.execute('SELECT * FROM fiscal_periods WHERE fiscal_year=?', (year,)).fetchone()
    return dict(row) if row else None


def latest_closed_year(connection, before=None):
    sql = 'SELECT MAX(fiscal_year) FROM fiscal_periods'
    row = connection.execute(sql + (' WHERE fiscal_year < ?' if before is not None else ''),
                             (before,) if before is not None else ()).fetchone()
    return row[0]


def asset_layers(asset):
    yield 'base', 'خرید اولیه', replace(asset, cost_entries=[])
    for entry in asset.cost_entries:
        yield 'cost:' + entry.entry_id, entry.description, asset.cost_asset(entry)


def included_asset(asset, year):
    return replace(asset, cost_entries=[e for e in asset.cost_entries
                                       if parse_jalali(e.purchase_date).year <= year])


def report_values(asset, result):
    from services.io_service import _export_row
    values = _export_row(asset,result)
    if result.fiscal_year==BASELINE_YEAR:
        values[11] = values[12] = None  # The import gives cumulative reserves, not annual expense/months.
    return values


def baseline_result(layer):
    return DepreciationResult(layer.asset_code, BASELINE_YEAR, 0,
        layer.cost-layer.prior_depreciation, 0, layer.prior_depreciation,
        layer.cost-layer.prior_depreciation,
        'مانده واردشده پایان ۱۴۰۴؛ فاقد جزئیات محاسبات سنوات قبل',
        layer.cost, layer.salvage, layer.prior_depreciation)


class FiscalCalculator:
    """Read-only batch calculator. A closed year never calls a calculation formula."""
    def __init__(self, connection, year):
        self.conn, self.year = connection, year
        self.closed = period(connection, year)
        self.opening_year = latest_closed_year(connection, before=year)

    def details(self, asset, opening=None):
        asset.validate()
        opening = opening or {}
        out = []
        for key, name, layer in asset_layers(asset):
            if self.year == BASELINE_YEAR:
                result = baseline_result(layer)
            elif self.opening_year is None:
                result = _calculate_layer(layer, self.year)
            else:
                previous = opening.get(key)
                if parse_jalali(layer.purchase_date).year <= self.opening_year and previous is None:
                    raise FiscalError('مانده انتقالی هزینه در سال بسته‌شده موجود نیست؛ اطلاعات باید بررسی شود.')
                result = _calculate_layer(layer, self.year, opening_year=self.opening_year,
                                          opening_depreciation=previous if previous is not None else 0)
            out.append((key, name, layer, result))
        return out

    def opening_balances(self, assets):
        assets = list(assets)
        opening = {}
        if assets and self.opening_year is not None:
            codes = [a.asset_code for a in assets]
            for row in self.conn.execute('SELECT asset_code,layer_key,result_json FROM fiscal_layers '
                    f'WHERE fiscal_year=? AND asset_code IN ({",".join("?" for _ in codes)})',
                    [self.opening_year, *codes]):
                opening.setdefault(row['asset_code'], {})[row['layer_key']] = json.loads(row['result_json'])['accumulated_end']
        return opening

    def batch(self, assets):
        assets = list(assets)
        opening = self.opening_balances(assets)
        for asset in assets:
            details = self.details(asset, opening.get(asset.asset_code))
            yield asset, aggregate_results(asset.asset_code, self.year, [d[3] for d in details]), details

    def frozen_batches(self, size=250):
        cursor = self.conn.execute('SELECT * FROM fiscal_assets WHERE fiscal_year=? ORDER BY asset_code', (self.year,))
        while rows := cursor.fetchmany(size):
            yield [(asset_from_json(row['asset_json']),
                    DepreciationResult(**json.loads(row['result_json'])),
                    json.loads(row['values_json'])) for row in rows]


def calculation_details(connection, asset, year):
    calculator = FiscalCalculator(connection, year)
    if calculator.closed:
        return [(row['layer_key'], asset_from_json(row['input_json']),
                 DepreciationResult(**json.loads(row['result_json'])))
                for row in connection.execute('SELECT * FROM fiscal_layers WHERE fiscal_year=? AND asset_code=? '
                    "ORDER BY CASE WHEN layer_key='base' THEN 0 ELSE 1 END,layer_key", (year, asset.asset_code))]
    _, _, details = next(calculator.batch([asset]))
    return [(key, layer, result) for key, _, layer, result in details]


def check_asset_write(connection, asset, *, deleting=False):
    """Allow future policy changes, preserve historical balances and capital layers."""
    closed_year = latest_closed_year(connection)
    if closed_year is None:
        return
    saved = connection.execute('SELECT asset_json FROM fiscal_assets WHERE fiscal_year=? AND asset_code=?',
                               (closed_year, asset.asset_code)).fetchone()
    if saved:
        if deleting:
            raise FiscalError('دارایی دارای سابقه در سال بسته‌شده قابل حذف نیست.')
        old = asset_from_json(saved[0])
        if old.depreciable != asset.depreciable:
            raise FiscalError('وضعیت مشمول استهلاک دارایی دارای سابقه بسته‌شده قابل تغییر نیست.')
        fixed = ('purchase_date','operation_date','cost','salvage','prior_depreciation','prior_months')
        original = {key: layer for key, _, layer in asset_layers(old)}
        current = {key: layer for key, _, layer in asset_layers(asset)}
        for key, previous in original.items():
            now = current.get(key)
            if now is None or any(getattr(previous, c) != getattr(now, c) for c in fixed):
                raise FiscalError('مبلغ، تاریخ، اسقاط و ذخیره هزینه ثبت‌شده در سال بسته‌شده قابل تغییر یا حذف نیست. '
                                 'هزینه جدید را با تاریخ سال باز ثبت کنید؛ نرخ و روش برای سال‌های باز قابل تغییر است.')
        for key, layer in current.items():
            if key not in original and parse_jalali(layer.purchase_date).year <= closed_year:
                raise FiscalError('هزینه جدید نمی‌تواند در سال بسته‌شده ثبت شود.')
    elif not deleting and parse_jalali(asset.purchase_date).year <= closed_year:
        raise FiscalError('دارایی جدید نمی‌تواند با تاریخ خرید سال بسته‌شده ثبت شود.')


def validate_fiscal_archive(connection):
    """Validate saved facts on restore without recalculating historical formulas."""
    rows = connection.execute('SELECT fiscal_year,kind,asset_count FROM fiscal_periods ORDER BY fiscal_year').fetchall()
    years = [row[0] for row in rows]
    if years and years != list(range(BASELINE_YEAR,years[-1]+1)):
        raise FiscalError('ترتیب سال‌های بسته‌شده در بک‌آپ معتبر نیست.')
    for year,kind,count in rows:
        if not BASELINE_YEAR<=year<=1600 or kind!=('baseline' if year==BASELINE_YEAR else 'annual'):
            raise FiscalError('نوع یا سال سوابق بسته‌شده معتبر نیست.')
        actual = connection.execute('SELECT COUNT(*) FROM fiscal_assets WHERE fiscal_year=?',(year,)).fetchone()[0]
        if actual!=count:
            raise FiscalError('تعداد دارایی‌های ثبت‌شده در سال بسته‌شده با سوابق آن برابر نیست.')
    if connection.execute('SELECT 1 FROM fiscal_assets a WHERE NOT EXISTS '
        '(SELECT 1 FROM fiscal_periods p WHERE p.fiscal_year=a.fiscal_year) OR NOT EXISTS '
        "(SELECT 1 FROM fiscal_layers l WHERE l.fiscal_year=a.fiscal_year AND l.asset_code=a.asset_code AND l.layer_key='base') LIMIT 1").fetchone():
        raise FiscalError('سوابق محاسبات دارایی در بک‌آپ ناقص است.')
    if connection.execute('SELECT 1 FROM fiscal_layers l WHERE NOT EXISTS '
        '(SELECT 1 FROM fiscal_assets a WHERE a.fiscal_year=l.fiscal_year AND a.asset_code=l.asset_code) LIMIT 1').fetchone():
        raise FiscalError('سوابق هزینه‌ها در بک‌آپ به دارایی معتبر متصل نیست.')
    try:
        for year,code,asset_json,result_json,values_json in connection.execute('SELECT * FROM fiscal_assets'):
            asset = asset_from_json(asset_json)
            result = DepreciationResult(**json.loads(result_json))
            values = json.loads(values_json)
            amounts = [result.cost_total,result.salvage_total,result.accumulated_start,
                       result.depreciation,result.accumulated_end,result.book_value_end]
            if (asset.asset_code!=code or result.asset_code!=code or result.fiscal_year!=year
                or not all(isinstance(n,(int,float)) and math.isfinite(n) and n>=0 for n in amounts)
                or not math.isclose(result.cost_total,result.accumulated_end+result.book_value_end,abs_tol=.01)
                or len(values)!=25 or values[0]!=code
                or values[4]!=result.cost_total or values[13]!=result.accumulated_end or values[14]!=result.book_value_end):
                raise FiscalError('مانده یا اطلاعات گزارش سال بسته‌شده ناسازگار است.')
            keys = {key for key,_,_ in asset_layers(asset)}
            recorded = {row[0] for row in connection.execute('SELECT layer_key FROM fiscal_layers WHERE fiscal_year=? AND asset_code=?',(year,code))}
            if keys!=recorded:
                raise FiscalError('سوابق هزینه‌های تکمیلی سال بسته‌شده ناقص است.')
        for year,code,key,input_json,result_json in connection.execute('SELECT * FROM fiscal_layers'):
            layer = asset_from_json(input_json)
            result = DepreciationResult(**json.loads(result_json))
            if (layer.asset_code!=code or result.asset_code!=code or result.fiscal_year!=year
                or not all(isinstance(n,(int,float)) and math.isfinite(n) and n>=0
                           for n in (result.cost_total,result.accumulated_end,result.book_value_end))
                or not math.isclose(result.cost_total,result.accumulated_end+result.book_value_end,abs_tol=.01)):
                raise FiscalError('مانده هزینه در سال بسته‌شده ناسازگار است.')
    except (KeyError,TypeError,json.JSONDecodeError) as error:
        raise FiscalError('ساختار اطلاعات ذخیره‌شده سال مالی ناسازگار است.') from error


class FiscalService:
    def __init__(self, db, auth=None):
        self.db, self.auth = db, auth

    def require_admin(self):
        if self.auth:
            user = self.auth.current_user
            if not user or not user.is_admin or user.must_change_password:
                raise FiscalError('بستن سال مالی فقط برای مدیر سیستم پس از تکمیل ورود مجاز است.')
            return user.username
        return ''

    def periods(self):
        return [dict(row) for row in self.db.conn.execute('SELECT * FROM fiscal_periods ORDER BY fiscal_year')]

    def close_year(self, year, *, progress=None, username=None):
        from services.io_service import EXPORT_COLUMNS
        actor = self.require_admin()
        if username is not None and not self.auth:
            actor = username
        if isinstance(year, bool) or not isinstance(year, int) or not BASELINE_YEAR <= year <= 1600:
            raise FiscalError('سال مالی معتبر نیست.')
        conn = self.db.conn
        if conn.in_transaction:
            raise FiscalError('ابتدا عملیات ذخیره جاری را تکمیل کنید.')
        # One write transaction covers inputs, calculation and final totals; any failure rolls back.
        with conn:
            conn.execute('BEGIN IMMEDIATE')
            last = latest_closed_year(conn)
            expected = BASELINE_YEAR if last is None else last + 1
            if year != expected:
                raise FiscalError(f'سال‌ها باید به‌ترتیب بسته شوند. سال بعدی قابل بستن: {expected}')
            total = conn.execute('SELECT COUNT(*) FROM assets WHERE purchase_date <= ?',
                                 (f'{year}/12/31',)).fetchone()[0]
            if not conn.execute('SELECT 1 FROM assets LIMIT 1').fetchone():
                raise FiscalError('دارایی قابل ثبت در این سال وجود ندارد؛ ابتدا فایل نهایی را وارد کنید.')
            if progress:
                progress(0,total)
            conn.execute('INSERT INTO fiscal_periods(fiscal_year,kind,closed_by,app_version,formula_version,policy_json) '
                         'VALUES (?,?,?,?,?,?)', (year,'baseline' if year==BASELINE_YEAR else 'annual',actor,VERSION,
                         'imported-opening-1404' if year==BASELINE_YEAR else FORMULA_VERSION,
                         dumps({'purchase_cutoff_day':15,'base_year':BASE_YEAR,'db_writeoff_ratio':DB_WRITEOFF_RATIO,
                                'report_columns':EXPORT_COLUMNS,
                                'rounding':'half-up-rial','baseline':'imported; historical annual expense unavailable'})))
            from services.asset_pages import asset_batches
            calculator = FiscalCalculator(conn, year)
            done = 0
            totals = [0.0,0.0,0.0,0.0]
            for batch in asset_batches(conn):
                batch = [included_asset(a,year) for a in batch if parse_jalali(a.purchase_date).year <= year]
                for asset, result, details in calculator.batch(batch):
                    conn.execute('INSERT INTO fiscal_assets VALUES (?,?,?,?,?)',
                        (year,asset.asset_code,dumps(asdict(asset)),dumps(asdict(result)),dumps(report_values(asset,result))))
                    for key, _, layer, layer_result in details:
                        conn.execute('INSERT INTO fiscal_layers VALUES (?,?,?,?,?)',
                                     (year,asset.asset_code,key,dumps(asdict(layer)),dumps(asdict(layer_result))))
                    for i, value in enumerate((result.cost_total,result.depreciation,result.accumulated_end,result.book_value_end)):
                        totals[i] += value
                    done += 1
                if progress:
                    progress(done,total)
            conn.execute('UPDATE fiscal_periods SET asset_count=?,total_cost=?,total_depreciation=?, '
                         'total_accumulated=?,total_book_value=? WHERE fiscal_year=?', (done,*totals,year))
            conn.execute('INSERT INTO activity_log(event,username,details) VALUES (?,?,?)',
                         ('fiscal_close',actor,dumps({'year':year,'assets':done,
                            'formula':'imported-opening-1404' if year==BASELINE_YEAR else FORMULA_VERSION})))
        return period(conn,year)
