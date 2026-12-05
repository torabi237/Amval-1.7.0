"""Offline installation diagnostics; all sample data is temporary."""
import json
import tempfile
from pathlib import Path

from PyQt6.QtCore import QLibraryInfo
from PyQt6.QtGui import QIcon
from core.fonts import font_family
from core.paths import resource_path
from database.db_manager import DatabaseManager
from services.auth_service import AuthService
from services.backup_service import BackupService
from services.report_service import Report, export_excel, export_pdf
from services.restore_service import RestoreService
from services.license_service import load_public_keys
from core.depreciation import Asset, CostEntry, calculate


def check_installation(destination: str) -> int:
    results = {}
    try:
        results["icon"] = not QIcon(str(resource_path("assets/amval.ico"))).isNull()
        results["font"] = font_family() in ("B Nazanin", "Nazanin", "IRNazanin")
        results["translation"] = (Path(QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)) / "qtbase_fa.qm").is_file()
        results["publisher_key"] = bool(load_public_keys())
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        private = Ed25519PrivateKey.generate()
        private.public_key().verify(private.sign(b"installation check"), b"installation check")
        results["signature_runtime"] = True
        with tempfile.TemporaryDirectory(prefix="amval_check_") as directory:
            root = Path(directory)
            db = DatabaseManager(root / "test.db")
            try:
                auth = AuthService(db)
                user = auth.authenticate("admin", "123456")
                results["initial_password_change"] = user.must_change_password and auth.current_user is None
                backup = BackupService(db, directory=root / "backups")
                results["backup"] = backup.create_auto_backup().is_file()
                auth.change_password("123456", "Installation-check-password-2026")
                db.add_asset(Asset("01", "دارایی آزمایشی", "1402/01/01", "1402/01/01", 100000, useful_life=5))
                snapshot = backup.create_auto_backup()
                db.add_asset(Asset("02", "دارایی دوم", "1402/01/01", "1402/01/01", 200000, useful_life=5))
                restored = RestoreService(BackupService(db, auth, root / "backups")).restore(snapshot)
                results["restore"] = len(db.all_assets()) == 1 and auth.current_user is None and restored.safety_backup.is_file()
                from dataclasses import replace
                asset = db.get_asset("01")
                asset.asset_group = "building"
                db.update_asset(asset)
                db.save_cost_entry("01", CostEntry("C1", "هزینه تکمیلی", "1405/06/16", 60000, useful_life=5))
                asset = db.get_asset("01")
                results["monthly_cutoff_and_costs"] = calculate(asset, 1405).depreciation == 26000
                db.update_asset(replace(asset, custody_kind="person", custodian="تحویل‌گیرنده آزمایشی", custody_date="1405/01/15"))
                results["custody_history"] = len(db.custody_history("01")) == 2
                from services.health_service import HealthService
                health = HealthService(db.conn, 1405).scan()
                results["data_health"] = (health.asset_count == 1
                    and not any(item.severity == "critical" for item in health.findings))
                from services.io_service import export_template, import_assets
                export_template(root / "template.xlsx")
                imported = import_assets(root / "template.xlsx")
                results["empty_import_template"] = not imported.assets and not imported.errors
                from openpyxl import load_workbook
                from services.io_service import ACCOUNTING_HEADERS, export_import_errors
                book = load_workbook(root / 'template.xlsx')
                sheet = book.active
                results['accounting_template_11_columns'] = (len(book.sheetnames) == 1
                    and [cell.value for cell in sheet[1]] == ACCOUNTING_HEADERS)
                for row, values in enumerate((
                    [20, 5, 0, '1404/01/15', 0, 100000, 'رایانه', None, None, '00101', 1],
                    [None, None, None, None, None, None, 'ناقص', None, None, None, 2]), 2):
                    for column, value in enumerate(values, 1):
                        sheet.cell(row, column, value)
                book.save(root / 'accounting.xlsx')
                book.close()
                partial = import_assets(root / 'accounting.xlsx')
                results['accounting_partial_read'] = (len(partial.assets) == 1 and len(partial.errors) == 1
                    and partial.asset_rows == {'ACC:00101': 2})
                from ui.accounting_import_dialog import AccountingImportDialog
                from services.io_service import accounting_preview
                classification = AccountingImportDialog(accounting_preview(root / 'accounting.xlsx'))
                results['accounting_classification_dialog'] = len(classification.choices()) == 1
                classification.close()
                from ui.import_issues_dialog import ImportIssuesDialog
                issues = ImportIssuesDialog('آزمایش ورود', partial.errors)
                results['accounting_issues_dialog'] = bool(issues.details.toPlainText())
                issues.close()
                export_import_errors(root / 'issues.xlsx', partial.errors)
                results['accounting_issues_export'] = (root / 'issues.xlsx').is_file()
                import_db = DatabaseManager(root / 'accounting.db')
                try:
                    counts = import_db.upsert_valid_many(partial.assets, False)
                    results['accounting_partial_write'] = counts == (1, 0, 0, [])
                    from services.import_drafts import ImportDraftService
                    drafts = ImportDraftService(import_db)
                    uploaded = drafts.upload(partial)
                    results['incomplete_import_persisted'] = uploaded['pending'] == 1 and uploaded['skipped'] == 1
                    record = drafts.get(drafts.page()[0]['id'])
                    from ui.import_drafts_dialog import DraftEditorDialog, ImportDraftsDialog
                    review = ImportDraftsDialog(drafts)
                    results['incomplete_import_list'] = review.table.rowCount() == 1
                    review.close()
                    editor = DraftEditorDialog(drafts, record['id'])
                    editor.edits['account_code'].setText('00102')
                    editor.save_temporary()
                    editor.close()
                    editor = DraftEditorDialog(drafts, record['id'])
                    editor.edits['purchase_date'].setText('1405/01/15')
                    editor.edits['cost'].setText('100000')
                    editor.edits['useful_life'].setText('5')
                    editor.complete()
                    results['incomplete_import_repaired'] = (drafts.count() == 0
                        and drafts.count(status='resolved') == 1 and import_db.exists('ACC:00102'))
                    editor.close()
                finally:
                    import_db.close()
                from ui.main_window import MainWindow
                from ui.asset_dialogs import AssetDetailsDialog, AssetDialog
                window = MainWindow(db)
                window.wait_for_data()
                details = AssetDetailsDialog(window, "01")
                form = AssetDialog(window, db.get_asset("01"))
                results["asset_forms"] = details.cost_table.rowCount() == 2 and form.group.currentData() == "building"
                form.close()
                details.close()
                from ui.report_dialog import ReportDialog
                from PyQt6.QtPrintSupport import QPrintDialog
                report_dialog = ReportDialog(window)
                report_dialog.exclude_fully_depreciated.setChecked(True)
                results["report_opening_filter"] = report_dialog.update_preview() and len(report_dialog.build_report().rows) == 1
                report_dialog.preview.setZoomFactor(1.0)
                report_dialog.preview.zoomIn()
                results["report_preview_zoom"] = report_dialog.preview.zoomFactor() > 1.0
                print_dialog = QPrintDialog(report_dialog.printer, report_dialog)
                results["report_print_dialog"] = print_dialog.printer() is report_dialog.printer
                print_dialog.close()
                report_dialog.close()
                window.close()
                from services.fiscal_service import FiscalService,FiscalCalculator,latest_closed_year
                fiscal = FiscalService(db)
                baseline = fiscal.close_year(1404)
                closed = fiscal.close_year(1405)
                results['fiscal_year_closing'] = baseline['total_accumulated']==0 and closed['total_depreciation']==26000
                archived_backup = backup.create_auto_backup()
                db.update_asset(replace(db.get_asset('01'),useful_life=10))
                frozen = next(FiscalCalculator(db.conn,1405).frozen_batches())[0]
                results['fiscal_immutable_report'] = frozen[1].depreciation==26000 and frozen[0].useful_life==5
                next_result = next(FiscalCalculator(db.conn,1406).batch([db.get_asset('01')]))[1]
                results['fiscal_carry_forward'] = next_result.accumulated_start==26000 and next_result.depreciation==22000
                RestoreService(backup).restore(archived_backup)
                results['fiscal_archive_restore'] = latest_closed_year(db.conn)==1405 and next(
                    FiscalCalculator(db.conn,1405).frozen_batches())[0][1].depreciation==26000
                from ui.fiscal_dialog import FiscalDialog
                fiscal_dialog = FiscalDialog(window)
                results['fiscal_dialog'] = len(fiscal_dialog.records)==2 and fiscal_dialog.next_year==1406
                fiscal_dialog.close()
                report = Report("گزارش آزمایشی", 1405, ["شرح", "مبلغ"], ["text", "money"], [["دارایی آزمایشی", 120000]])
                export_pdf(root / "test.pdf", report)
                export_excel(root / "test.xlsx", report)
                results["pdf"] = (root / "test.pdf").read_bytes().startswith(b"%PDF")
                from openpyxl import load_workbook
                book = load_workbook(root / "test.xlsx")
                results["excel"] = book.active.max_row > 1
                book.close()
            finally:
                db.close()
        results["ok"] = all(results.values())
    except Exception as error:
        results.update(ok=False, error=str(error))
    Path(destination).write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if results["ok"] else 1
