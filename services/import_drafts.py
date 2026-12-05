"""Persistent incomplete spreadsheet rows, isolated from financial assets."""
import json

import pandas as pd

from core.jalali_util import normalize_digits, normalize_text
from services import io_service as io

SCHEMA = (
    "CREATE TABLE IF NOT EXISTS import_drafts (id INTEGER PRIMARY KEY, "
    "source_digest TEXT NOT NULL, source_name TEXT NOT NULL, sheet_name TEXT NOT NULL, "
    "row_number INTEGER NOT NULL, payload_json TEXT NOT NULL, error TEXT NOT NULL, "
    "display_title TEXT NOT NULL DEFAULT '', account_code TEXT NOT NULL DEFAULT '', "
    "status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','resolved','archived')), "
    "resolved_code TEXT NOT NULL DEFAULT '', revision INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, "
    "updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, "
    "UNIQUE(source_digest,sheet_name,row_number))",
    "CREATE INDEX IF NOT EXISTS import_drafts_status ON import_drafts(status,id)",
)
COLUMNS = {'id','source_digest','source_name','sheet_name','row_number','payload_json','error',
           'display_title','account_code','status','resolved_code','revision','created_at','updated_at'}


def validate_archive(conn):
    columns = {r[1] for r in conn.execute('PRAGMA table_info(import_drafts)')}
    if not COLUMNS <= columns:
        raise ValueError('جدول نواقص ورود در بک‌آپ موجود نیست یا ناسازگار است.')
    for encoded, status, number in conn.execute('SELECT payload_json,status,row_number FROM import_drafts'):
        payload = json.loads(encoded)
        if (not isinstance(payload, dict) or payload.get('kind') not in ('asset','cost')
                or not isinstance(payload.get('raw'), dict) or not isinstance(payload.get('fields'), dict)
                or not isinstance(payload.get('choices', {}), dict)
                or status not in ('open','resolved','archived') or number < 2):
            raise ValueError('اطلاعات نواقص ورود در بک‌آپ معتبر نیست.')


def payload_frame(payload):
    raw = dict(payload['raw'])
    fields = payload['fields']
    cost = payload['kind'] == 'cost'
    for key, value in fields.items():
        if not cost and payload.get('accounting') and key in ('asset_code','asset_group','method'):
            continue
        if cost:
            name = io.COST_FIELDS.get(key)
            matches = [col for col in raw if name and io._norm(col) == io._norm(name)]
        else:
            aliases = io.COLUMN_ALIASES.get(key)
            name = aliases[0] if aliases else None
            matches = [col for col in raw if io._LOOKUP.get(io._norm(col)) == key]
        if name:
            raw[matches[0] if matches else name] = value
    return pd.DataFrame([raw], dtype=object)


class ImportDraftService:
    def __init__(self, db, auth=None):
        self.db, self.auth = db, auth
        self.db.conn.create_function('amval_import_search', 1, normalize_text, deterministic=True)

    def _session(self):
        if self.auth is not None and self.auth.current_user is None:
            raise ValueError('برای اصلاح نواقص وارد حساب کاربری شوید.')

    def count(self, search='', status='open', source_digest=None):
        where, args = self._where(search, status, source_digest)
        return self.db.conn.execute('SELECT COUNT(*) FROM import_drafts WHERE '+where, args).fetchone()[0]

    @staticmethod
    def _where(search, status, source_digest):
        where, args = ['status=?'], [status]
        if search:
            where.append('(instr(amval_import_search(display_title),?)>0 OR '
                         'instr(amval_import_search(account_code),?)>0 OR instr(amval_import_search(source_name),?)>0)')
            args.extend([normalize_text(search)]*3)
        if source_digest:
            where.append('source_digest=?')
            args.append(source_digest)
        return ' AND '.join(where), args

    def page(self, search='', status='open', offset=0, limit=100, source_digest=None):
        where, args = self._where(search, status, source_digest)
        rows = self.db.conn.execute('SELECT * FROM import_drafts WHERE '+where+' ORDER BY id LIMIT ? OFFSET ?',
                                    [*args, limit, offset]).fetchall()
        return [dict(row) for row in rows]

    def get(self, draft_id):
        row = self.db.conn.execute('SELECT * FROM import_drafts WHERE id=?', (draft_id,)).fetchone()
        if not row:
            raise ValueError('ردیف نیازمند بررسی پیدا نشد.')
        result = dict(row)
        result['payload'] = json.loads(result['payload_json'])
        return result

    def _stage(self, result, line, payload, error, sheet):
        fields = payload['fields']
        return self.db.conn.execute(
            'INSERT INTO import_drafts(source_digest,source_name,sheet_name,row_number,payload_json,error,display_title,account_code) '
            'VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(source_digest,sheet_name,row_number) DO NOTHING',
            (result.source_digest, result.source_name, sheet, line,
             json.dumps(payload, ensure_ascii=False, allow_nan=False), str(error),
             fields.get('title',''), fields.get('account_code',fields.get('parent_code','')))).rowcount

    def upload(self, result, overwrite=False):
        self._session()
        if not result.source_digest:
            raise ValueError('شناسه فایل ورودی موجود نیست؛ فایل را دوباره انتخاب کنید.')
        created = 0
        def persist(counts, failures):
            nonlocal created
            errors = dict(result.row_errors)
            for code, error in failures:
                errors[result.asset_rows[code]] = error
            for line, error in errors.items():
                created += self._stage(result, line, result.row_payloads[line], error, 'دارایی‌ها')
            failed_parents = {code for code, _ in failures}
            for line, payload in result.cost_payloads.items():
                error = result.cost_errors.get(line)
                if not error and normalize_digits(payload['fields'].get('parent_code', '')).strip() in failed_parents:
                    error = 'ثبت دارایی مادر انجام نشد؛ پس از اصلاح دارایی مادر، این هزینه را تکمیل کنید.'
                if error:
                    created += self._stage(result, line, payload, error, 'هزینه‌های تکمیلی')
        inserted, updated, skipped, failures = self.db.upsert_valid_many(result.assets, overwrite, on_complete=persist)
        return {'inserted': inserted, 'updated': updated, 'skipped': skipped, 'created': created,
                'pending': self.count(source_digest=result.source_digest)}

    def issues(self, source_digest):
        return [f"{row['sheet_name']}، سطر {row['row_number']}: {row['error']}" for row in self.db.conn.execute(
            "SELECT sheet_name,row_number,error FROM import_drafts WHERE source_digest=? AND status='open' ORDER BY sheet_name,row_number",
            (source_digest,))]

    def parse(self, payload):
        fields = payload['fields']
        frame = payload_frame(payload)
        if payload['kind'] == 'cost':
            code = normalize_digits(fields.get('parent_code','')).strip()
            parent = self.db.get_asset(code)
            if parent is None:
                raise ValueError('ابتدا دارایی مادر را تکمیل و ثبت کنید؛ شناسه مادر یافت نشد.')
            # Replace the selected cost layer while preserving every other layer.
            entry_id = normalize_digits(fields.get('entry_id','')).strip()
            parent.cost_entries = [e for e in parent.cost_entries if e.entry_id != entry_id]
            result = io.ImportResult(assets=[parent])
            io._import_costs(frame, result)
            if result.errors:
                raise ValueError(result.errors[0])
            return parent, parent.cost_entries[-1]
        options = dict(payload.get('choices', {}))
        if fields.get('asset_group'):
            options['group'] = io._group(fields['asset_group'])
        if fields.get('method'):
            options['method'] = io._method(fields['method'])
        account = normalize_digits(fields.get('account_code','')).strip()
        result = io.import_frame(frame,
            existing_lookup=lambda value: io.find_accounting_asset(self.db,value),
            accounting_choices={account: options})
        if result.errors or not result.assets:
            raise ValueError(result.errors[0] if result.errors else 'اطلاعات این ردیف قابل ثبت نیست.')
        return result.assets[0], None

    def save(self, draft_id, payload, *, expected_revision=None):
        self._session()
        current = self.get(draft_id)
        if current['status'] != 'open':
            raise ValueError('این ردیف قبلاً تعیین تکلیف شده است.')
        try:
            self.parse(payload)
            error = 'اطلاعات تکمیل شده است؛ برای انتقال به اموال «تکمیل و ثبت» را بزنید.'
        except (ValueError, io.ImportFormatError) as exc:
            error = str(exc)
        fields = payload['fields']
        with self.db.conn:
            cursor = self.db.conn.execute('UPDATE import_drafts SET payload_json=?,error=?,display_title=?,account_code=?, '
                "revision=revision+1,updated_at=CURRENT_TIMESTAMP WHERE id=? AND status='open' AND revision=?",
                (json.dumps(payload, ensure_ascii=False, allow_nan=False), error, fields.get('title',''),
                 fields.get('account_code',fields.get('parent_code','')), draft_id,
                 current['revision'] if expected_revision is None else expected_revision))
            if cursor.rowcount != 1:
                raise ValueError('این ردیف در پنجره دیگری تغییر کرده است.')
        return error

    def complete(self, draft_id, payload, *, overwrite=False, expected_revision=None):
        self._session()
        with self.db.conn:
            self.db.conn.execute('BEGIN IMMEDIATE')
            current = self.get(draft_id)
            if current['status'] != 'open':
                raise ValueError('این ردیف قبلاً تعیین تکلیف شده است.')
            if expected_revision is not None and current['revision'] != expected_revision:
                raise ValueError('این ردیف در پنجره دیگری تغییر کرده است؛ آن را دوباره باز کنید.')
            asset, cost = self.parse(payload)
            if cost is not None:
                original = self.db.get_asset(asset.asset_code)
                if not overwrite and any(e.entry_id == cost.entry_id for e in original.cost_entries):
                    raise ValueError('شناسه هزینه قبلاً ثبت شده است؛ برای جایگزینی، گزینه به‌روزرسانی را انتخاب کنید.')
                self.db._check_fiscal_write(asset)
                self.db._save_costs(asset)
            else:
                if self.db.exists(asset.asset_code) and not overwrite:
                    raise ValueError('این دارایی قبلاً ثبت شده است؛ برای جایگزینی، گزینه به‌روزرسانی را انتخاب کنید.')
                self.db._upsert_one(asset, overwrite)
            self.db.conn.execute("UPDATE import_drafts SET status='resolved',resolved_code=?,payload_json=?,error='',"
                'revision=revision+1,updated_at=CURRENT_TIMESTAMP WHERE id=?',
                (asset.asset_code,json.dumps(payload,ensure_ascii=False,allow_nan=False),draft_id))
        return asset.asset_code

    def archive(self, draft_id, *, reopen=False):
        self._session()
        with self.db.conn:
            self.db.conn.execute('UPDATE import_drafts SET status=?,revision=revision+1,updated_at=CURRENT_TIMESTAMP WHERE id=? AND status=?',
                ('open' if reopen else 'archived',draft_id,'archived' if reopen else 'open'))
