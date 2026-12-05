"""آزمون یکپارچگی گزارش، بدون تغییر بانک واقعی."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from io import BytesIO
from pathlib import Path
import re
import tempfile
import unittest

from PIL import Image
from openpyxl import load_workbook
from PyQt6.QtCore import Qt, QItemSelectionModel
from PyQt6.QtGui import QFontDatabase, QTextTable
from PyQt6.QtWidgets import QApplication
from core.depreciation import Asset
from database.db_manager import DatabaseManager
from services.organization import Organization
from services.report_service import Report, create_document, export_excel, export_pdf, report_html
from ui.main_window import MainWindow
from ui.organization_dialog import OrganizationDialog
from ui.report_dialog import ReportDialog


class ReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        if not QFontDatabase.families():
            QFontDatabase.addApplicationFont("C:/Windows/Fonts/tahoma.ttf")
        image = Image.new("RGBA", (32, 32), (12, 90, 170, 255))
        data = BytesIO()
        image.save(data, "PNG")
        cls.logo = data.getvalue()

    def test_organization_persistence_preserves_assets(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "assets.db"
            db = DatabaseManager(path)
            db.add_asset(Asset("001", "رایانه", "1402/01/01", "1402/01/01", 120000, useful_life=5))
            org = Organization(name="سازمان آزمایشی", economic_code="00123", phone="02100123", logo=self.logo)
            db.save_organization(org)
            db.close()
            db = DatabaseManager(path)
            self.assertEqual(db.get_organization(), org)
            self.assertEqual(db.get_asset("001").cost, 120000)
            org.logo = b""
            db.save_organization(org)
            self.assertEqual(db.get_organization().logo, b"")
            self.assertEqual(len(db.all_assets()), 1)
            db.close()

    def test_pdf_excel_logo_totals_and_literal_text(self):
        report = Report("گزارش <آزمایشی>", 1405, ["کد", "مبلغ", "شرح"], ["no", "money", "no"],
                        [["001", 120000, "=1+1"], ["002", 80000, "دارایی فارسی"]],
                        Organization(name="سازمان آزمایشی", address="تهران\nخیابان نمونه", logo=self.logo,
                                     report_note="توضیح پایان گزارش"))
        self.assertEqual(report.totals(), [None, 200000, None])
        self.assertIn("&lt;آزمایشی&gt;", report_html(report))
        doc = create_document(report)
        table = next(frame for frame in doc.rootFrame().childFrames() if isinstance(frame, QTextTable))
        self.assertEqual(table.cellAt(0, 0).firstCursorPosition().block().text(), "شرح")
        with tempfile.TemporaryDirectory() as temp:
            xlsx, pdf = Path(temp) / "report.xlsx", Path(temp) / "report.pdf"
            export_excel(xlsx, report)
            export_pdf(pdf, report)
            self.assertTrue(pdf.read_bytes().startswith(b"%PDF"))
            self.assertGreater(pdf.stat().st_size, 3000)
            ws = load_workbook(xlsx).active
            header = next(c.row for row in ws for c in row if c.value == "کد")
            self.assertEqual(ws.cell(header + 1, 1).value, "۰۰۱")
            self.assertEqual(ws.cell(header + 1, 2).value, 120000)
            self.assertEqual(ws.cell(header + 1, 3).data_type, "s")
            self.assertEqual(ws.cell(header + 4, 2).value, 200000)
            self.assertEqual(len(ws._images), 1)
            self.assertTrue(ws.sheet_view.rightToLeft)

    def test_wide_multipage_pdf_numeric_first_column(self):
        report = Report("گزارش کامل", 1405, [f"ستون {i}" for i in range(16)], ["money"] * 16,
                        [[float(r)] * 16 for r in range(1, 151)])
        with tempfile.TemporaryDirectory() as temp:
            pdf, xlsx = Path(temp) / "wide.pdf", Path(temp) / "wide.xlsx"
            export_pdf(pdf, report)
            export_excel(xlsx, report)
            self.assertGreater(len(re.findall(rb"/Type\s*/Page\b", pdf.read_bytes())), 1)
            ws = load_workbook(xlsx).active
            self.assertEqual(ws.cell(156, 1).value, sum(range(1, 151)))

    def test_dialog_scopes_order_columns_and_organization_form(self):
        db = DatabaseManager(":memory:")
        for code, title, cost in (("001", "رایانه", 120000), ("002", "خودرو", 80000)):
            db.add_asset(Asset(code, title, "1402/01/01", "1402/01/01", cost, useful_life=5))
        db.save_organization(Organization(name="سازمان تست", logo=self.logo))
        window = MainWindow(db)
        window.wait_for_data()
        window.table.sortByColumn(4, Qt.SortOrder.AscendingOrder)
        dialog = ReportDialog(window)
        self.assertEqual([r[0] for r in dialog.report.rows], ["002", "001"])
        self.assertEqual(dialog.report.organization.name, "سازمان تست")
        self.assertGreater(dialog.preview.pageCount(), 0)
        window.search.setText("رایانه")
        self.assertEqual([r[0] for r in dialog.build_report().rows], ["001"])
        dialog.scope.setCurrentIndex(1)
        self.assertEqual(len(dialog.build_report().rows), 2)
        dialog.scope.setCurrentIndex(2)
        with self.assertRaises(ValueError):
            dialog.build_report()
        window.table.selectionModel().select(window.proxy.index(0, 0),
            QItemSelectionModel.SelectionFlag.ClearAndSelect | QItemSelectionModel.SelectionFlag.Rows)
        self.assertEqual([r[0] for r in dialog.build_report().rows], ["001"])
        dialog.select_columns(False)
        with self.assertRaises(ValueError):
            dialog.build_report()
        dialog.columns.item(4).setCheckState(Qt.CheckState.Checked)
        dialog.include_org.setChecked(False)
        single = dialog.build_report()
        self.assertEqual(single.rows, [[120000]])
        self.assertIsNone(single.organization)
        form = OrganizationDialog(db, window)
        form.fields["name"].setText("سازمان جدید")
        form.fields["economic_code"].setText("001122")
        form.remove_logo()
        form.accept()
        self.assertEqual(db.get_organization().name, "سازمان جدید")
        self.assertEqual(db.get_organization().economic_code, "001122")
        self.assertEqual(db.get_organization().logo, b"")
        form.close()
        dialog.close()
        window.close()
        db.close()


if __name__ == "__main__":
    unittest.main()
