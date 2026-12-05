"""ورودی فارسی، محاسبات خام، فونت و خروجی‌های قابل بازیابی."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path
import tempfile
import unittest

from openpyxl import load_workbook
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QDialog

from core.depreciation import Asset, calculate_many
from core.fonts import font_family
from core.presentation import fa_number, fa_text
from database.db_manager import DatabaseManager
from services.io_service import export_assets, export_template, import_assets
from services.report_service import Report, create_document
from ui.main_window import AssetDialog, MainWindow
from ui.organization_dialog import OrganizationDialog
from ui.theme import apply_theme


class PresentationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        apply_theme(cls.app)

    def setUp(self):
        self.db = DatabaseManager(":memory:")
        for code, title, cost in (("001", "رایانه", 9000), ("002", "خودرو", 120000)):
            self.db.add_asset(Asset(code, title, "1402/01/01", "1402/01/01", cost, useful_life=5))

    def tearDown(self):
        self.db.close()

    def test_digits_and_font(self):
        self.assertEqual(fa_number(1234567, 0, True), "۱٬۲۳۴٬۵۶۷")
        self.assertEqual(fa_number(1234567, grouped=True), "۱٬۲۳۴٬۵۶۷")
        self.assertEqual(fa_number(2.5), "۲٫۵")
        self.assertEqual(fa_text("١٤٠٥/01/02"), "۱۴۰۵/۰۱/۰۲")
        self.assertEqual(fa_text("name123@example.com"), "name123@example.com")
        self.assertIn("Nazanin", font_family())
        self.assertEqual(self.app.font().family(), font_family())

    def test_persian_form_input_retains_numeric_values_and_jalali_dates(self):
        dialog = AssetDialog(asset=self.db.get_asset("001"))
        self.assertEqual(dialog.code_edit.text(), "۰۰۱")
        self.assertEqual(dialog.purchase_edit.text(), "۱۴۰۲/۰۱/۰۱")
        self.assertEqual(dialog.cost.text(), "۹٬۰۰۰")
        dialog.purchase_edit.setText("۱۴۰۳/۰۲/۱۵")
        dialog.cost.lineEdit().setText("۲٬۵۰۰٬۰۰۰")
        dialog.cost.interpretText()
        self.assertEqual(dialog.cost.value(), 2500000)
        dialog.life.lineEdit().setText("۷٫۵")
        dialog.life.interpretText()
        self.assertEqual(dialog.life.value(), 7.5)
        dialog.accept()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.assertEqual(dialog.asset.asset_code, "001")
        self.assertEqual(dialog.asset.purchase_date, "1403/02/15")
        self.assertEqual(dialog.asset.cost, 2500000)
        dialog.close()

    def test_filter_sort_metrics_and_empty_state(self):
        window = MainWindow(self.db)
        window.wait_for_data()
        window.table.sortByColumn(4, Qt.SortOrder.DescendingOrder)
        self.assertEqual(window.proxy.index(0, 0).data(), "۰۰۲")
        self.assertEqual(window.proxy.index(0, 4).data(Qt.ItemDataRole.UserRole), 120000)
        window.search.setText("۰۰۱")
        self.assertEqual(window.proxy.rowCount(), 1)
        self.assertEqual(window.count_card.value.text(), "۱")
        self.assertEqual(window.cost_card.value.text(), "۹٬۰۰۰")
        self.assertEqual(window.year.text(), "۱۴۰۵")
        window.search.setText("وجود ندارد")
        self.assertEqual(window.table_stack.currentIndex(), 1)
        self.assertEqual(window.count_card.value.text(), "۰")
        window.close()

    def test_reports_excel_and_persian_import_template(self):
        report = Report("گزارش 1405", 1405, ["کد", "تاریخ", "مبلغ"], ["no", "no", "money"],
                        [["001", "1402/01/01", 120000]])
        doc = create_document(report)
        self.assertEqual(doc.defaultFont().family(), font_family())
        text = doc.toPlainText()
        self.assertIn("۱۴۰۲/۰۱/۰۱", text)
        self.assertIn("۱۲۰٬۰۰۰", text)
        self.assertNotRegex(text, r"[0-9]")
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "assets.xlsx"
            export_assets(path, calculate_many(self.db.all_assets(), 1405), 1405)
            ws = load_workbook(path).active
            self.assertEqual(ws["A2"].value, "۰۰۱")
            self.assertEqual(ws["C2"].value, "۱۴۰۲/۰۱/۰۱")
            self.assertEqual(ws["E2"].value, 9000)
            self.assertIn("fa-IR", ws["E2"].number_format)
            self.assertEqual(ws["E2"].font.name, font_family())
            template = Path(temp) / "template.xlsx"
            export_template(template)
            imported = import_assets(template)
            self.assertFalse(imported.errors)
            self.assertFalse(imported.assets)  # The requested template is deliberately empty.
            self.assertEqual(load_workbook(template).sheetnames, ["دارایی‌ها"])

    def test_organization_numeric_fields_are_canonical(self):
        dialog = OrganizationDialog(self.db)
        dialog.fields["name"].setText("سازمان نمونه")
        dialog.fields["phone"].setText("۰۲۱۱۲۳۴۵۶۷۸")
        dialog.fields["economic_code"].setText("۰۰۱۱۲۲۳۳")
        dialog.fields["email"].setText("info123@example.com")
        dialog.accept()
        saved = self.db.get_organization()
        self.assertEqual(saved.phone, "02112345678")
        self.assertEqual(saved.economic_code, "00112233")
        self.assertEqual(saved.email, "info123@example.com")
        reopened = OrganizationDialog(self.db)
        self.assertEqual(reopened.fields["phone"].text(), "۰۲۱۱۲۳۴۵۶۷۸")
        reopened.close()
        dialog.close()


if __name__ == "__main__":
    unittest.main()
