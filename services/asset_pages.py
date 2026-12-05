"""Disk-backed calculated view: bounded batches, consistent snapshot, global SQL paging."""
from pathlib import Path
from math import floor
import sqlite3
import tempfile

from PyQt6.QtCore import QThread, pyqtSignal

from core.asset_catalog import ASSET_GROUPS
from core.depreciation import Asset, CostEntry, DepreciationResult, calculate, aggregate_results
from core.jalali_util import normalize_text, parse_jalali
from database.db_manager import _COLS, COST_COLS
from services.io_service import _export_row, EXPORT_COLUMNS
from services.fiscal_service import FiscalCalculator, asset_from_json, period, included_asset, BASELINE_YEAR, report_values

BATCH_SIZE = 250


def fully_depreciated_at_opening(values):
    """Compare displayed whole-rial amounts; keep invalid and future-purchase rows."""
    cost, opening = values[4], values[6]
    return (values[7] is not None and cost is not None and cost > 0 and opening is not None
            and floor(cost + 0.5) == floor(opening + 0.5))


def hydrate(connection, rows):
    rows = list(rows)
    if not rows:
        return []
    codes = [row['asset_code'] for row in rows]
    costs = {code: [] for code in codes}
    for row in connection.execute(
            f"SELECT * FROM asset_costs WHERE asset_code IN ({','.join('?' for _ in codes)}) "
            "ORDER BY purchase_date, entry_id", codes):
        costs[row['asset_code']].append(CostEntry(**{c: row[c] for c in COST_COLS}))
    return [Asset(asset_code=row['asset_code'], **{c: row[c] for c in _COLS},
                  cost_entries=costs[row['asset_code']]) for row in rows]


def asset_batches(connection, size=BATCH_SIZE):
    cursor = connection.execute('SELECT * FROM assets ORDER BY asset_code')
    while rows := cursor.fetchmany(size):
        yield hydrate(connection, rows)


class CalculationJob(QThread):
    progress = pyqtSignal(int, int)
    ready = pyqtSignal()
    failed = pyqtSignal(str)

    def __init__(self, db, year, parent=None):
        super().__init__(parent)
        self.folder = tempfile.TemporaryDirectory(prefix='amval-view-', ignore_cleanup_errors=True)
        self.snapshot = Path(self.folder.name) / 'snapshot.db'
        self.results = Path(self.folder.name) / 'results.db'
        self.source = db.path
        self.year = year
        # SQLite in-memory connections cannot be reopened on another thread.
        if self.source == ':memory:':
            target = sqlite3.connect(self.snapshot)
            try:
                db.conn.backup(target)
            finally:
                target.close()

    def check_cancel(self, *_):
        if self.isInterruptionRequested():
            raise InterruptedError()

    def run(self):
        source = target = results = None
        try:
            if self.source != ':memory:':
                source = sqlite3.connect(Path(self.source).resolve().as_uri() + '?mode=ro', uri=True)
                target = sqlite3.connect(self.snapshot)
                source.backup(target, pages=256, progress=self.check_cancel, sleep=0.01)
                target.close()
                target = None
                source.close()
            source = sqlite3.connect(self.snapshot)
            source.row_factory = sqlite3.Row
            results = sqlite3.connect(self.results)
            columns = ','.join(f'c{i} {"REAL" if kind in ("money", "int", "rate") else "TEXT"}'
                               for i, (_, kind) in enumerate(EXPORT_COLUMNS))
            results.execute(f'CREATE TABLE calculated ({columns}, blob TEXT, class_key TEXT, '
                            'method_key TEXT, valid INTEGER, PRIMARY KEY(c0))')
            calculator = FiscalCalculator(source, self.year)
            total = (calculator.closed['asset_count'] if calculator.closed else
                     source.execute('SELECT COUNT(*) FROM assets WHERE purchase_date <= ?',
                                    (f'{self.year}/12/31',)).fetchone()[0])
            done = 0
            self.progress.emit(done, total)
            def live_batches():
                for assets in asset_batches(source):
                    # An open year shows exactly the same population the year close will archive:
                    # no asset acquired after this year and no cost layer dated after it.
                    assets = [included_asset(a, self.year) for a in assets
                              if parse_jalali(a.purchase_date).year <= self.year]
                    if not assets:
                        continue
                    opening = calculator.opening_balances(assets)
                    output = []
                    # Invalid assets retain the existing explicit error row behavior.
                    for asset in assets:
                        self.check_cancel()
                        try:
                            details = calculator.details(asset,opening.get(asset.asset_code))
                            result = aggregate_results(asset.asset_code,self.year,[d[3] for d in details])
                        except ValueError:
                            result = None
                        output.append((asset,result,report_values(asset,result) if result else _export_row(asset,result)))
                    yield output
            batches = calculator.frozen_batches() if calculator.closed else live_batches()
            for batch in batches:
                output = []
                for asset, result, values in batch:
                    self.check_cancel()
                    output.append([*values, normalize_text(' '.join(str(v) for v in values if v is not None)),
                                   ASSET_GROUPS[asset.asset_group][0],
                                   asset.method if asset.depreciable else 'NONE', int(result is not None)])
                results.executemany(f'INSERT INTO calculated VALUES ({",".join("?" for _ in range(len(EXPORT_COLUMNS)+4))})', output)
                results.commit()
                done += len(batch)
                self.progress.emit(done, total)
            self.check_cancel()
            results.execute('CREATE INDEX by_class_method ON calculated(class_key, method_key)')
            for column in (1, 2, 4, 12, 14, 16):
                self.check_cancel()
                results.execute(f'CREATE INDEX sort_{column} ON calculated(c{column}, c0)')
            results.commit()
            self.ready.emit()
        except InterruptedError:
            pass
        except Exception as error:
            self.failed.emit(str(error))
        finally:
            for connection in (source, target, results):
                if connection is not None:
                    connection.close()


class PageReader:
    def __init__(self, job):
        self.year = job.year
        self.conn = sqlite3.connect(job.results.as_uri() + '?mode=ro', uri=True)
        self.conn.row_factory = sqlite3.Row
        self.assets = sqlite3.connect(job.snapshot.as_uri() + '?mode=ro', uri=True)
        self.assets.row_factory = sqlite3.Row
        self.period = period(self.assets,self.year)

    @staticmethod
    def where(text='', method='', asset_class='', exclude_fully_depreciated=False):
        terms, parameters = [], []
        for token in normalize_text(text).split():
            terms.append("blob LIKE ? ESCAPE '\\'")
            parameters.append('%' + token.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%')
        for column, value in (('method_key', method), ('class_key', asset_class)):
            if value:
                terms.append(column + '=?')
                parameters.append(value)
        if exclude_fully_depreciated:
            terms.append('NOT (valid=1 AND c4>0 AND ROUND(c6,0)=ROUND(c4,0))')
        return (' WHERE ' + ' AND '.join(terms) if terms else ''), parameters

    def summary(self, filters, exclude_fully_depreciated=False):
        where, args = self.where(*filters, exclude_fully_depreciated=exclude_fully_depreciated)
        row = self.conn.execute('SELECT COUNT(*), COALESCE(SUM(c4),0), COALESCE(SUM(c12),0) FROM calculated' + where, args).fetchone()
        return tuple(row)

    def values(self, filters=('', '', ''), sort=0, descending=False, limit=None, offset=0,
               exclude_fully_depreciated=False):
        where, args = self.where(*filters, exclude_fully_depreciated=exclude_fully_depreciated)
        sort = sort if sort in range(len(EXPORT_COLUMNS)) else 0
        sql = 'SELECT * FROM calculated' + where + f' ORDER BY c{sort} {"DESC" if descending else "ASC"}, c0 ASC'
        if limit is not None:
            sql += ' LIMIT ? OFFSET ?'
            args += [limit, offset]
        for row in self.conn.execute(sql, args):
            yield row

    def page(self, filters, sort, descending, size, offset):
        values = list(self.values(filters, sort, descending, size, offset))
        if not values:
            return [], []
        codes = [row['c0'] for row in values]
        if self.period:
            assets = {row['asset_code']:asset_from_json(row['asset_json']) for row in self.assets.execute(
                f'SELECT asset_code,asset_json FROM fiscal_assets WHERE fiscal_year=? AND asset_code IN ({",".join("?" for _ in codes)})',
                [self.year,*codes])}
        else:
            assets = {a.asset_code: a for a in hydrate(self.assets, self.assets.execute(
                f'SELECT * FROM assets WHERE asset_code IN ({",".join("?" for _ in codes)})', codes))}
        rows = []
        for row in values:
            result = DepreciationResult(row['c0'], self.year, int(row['c11'] or 0), row['c7'],
                                       row['c12'], row['c13'], row['c14'], row['c15'] or '',
                                       row['c4'], row['c5'], row['c6']) if row['valid'] else None
            rows.append((assets[row['c0']], result))
        return rows, [tuple(row[f'c{i}'] for i in range(len(EXPORT_COLUMNS))) for row in values]

    def close(self):
        self.conn.close()
        self.assets.close()
