import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QApplication

from core.depreciation import Asset, CostEntry, calculate
from database.db_manager import DatabaseManager
from services.asset_pages import PageReader
from ui.main_window import MainWindow
from ui.report_dialog import ReportDialog
from ui.theme import apply_theme


class PagingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        apply_theme(cls.app)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = DatabaseManager(Path(self.temp.name) / 'assets.db')
        self.db.upsert_many([Asset(f'{i:04}', f'دارایی {i}', '1405/01/15', '1405/01/15',
                                  i * 1000, useful_life=5, asset_group='office',
                                  cost_entries=[CostEntry('cost', 'ارتقا', '1405/07/16', 500, useful_life=5)])
                             for i in range(1, 326)], False)
        self.window = MainWindow(self.db)
        self.window.wait_for_data()

    def tearDown(self):
        self.window.close()
        self.db.close()
        self.temp.cleanup()

    def test_global_paging_sort_and_totals_without_recalculation(self):
        w = self.window
        self.assertEqual(w.model.rowCount(), 100)
        self.assertEqual(w.page_count, 4)
        self.assertEqual(w.matched_count, 325)
        with patch('services.asset_pages.calculate', side_effect=AssertionError('Recalculation')):
            w.table.sortByColumn(4, Qt.SortOrder.DescendingOrder)
            self.assertEqual(w.model.rows[0][0].asset_code, '0325')
            w.go_page(3)
            self.assertEqual(w.model.rowCount(), 25)
            self.assertEqual(w.model.rows[-1][0].asset_code, '0001')
            w.search.setText('۰۳۲۵')
            self.assertEqual(w.matched_count, 1)
            self.assertEqual(w.model.rows[0][0].asset_code, '0325')
            self.assertEqual(w.reader.summary(w.filters)[1], 325500)
            w.search.setText('%')
            self.assertEqual(w.matched_count, 0)
            w.search.clear()
            w.page_sizes.setCurrentIndex(0)
            self.assertEqual(w.model.rowCount(), 50)
            self.assertEqual(w.page_count, 7)

    def test_report_all_pages_and_bounded_preview_and_column_search(self):
        w = self.window
        w.go_page(2)
        dialog = ReportDialog(w)
        self.assertEqual(dialog.tabs.currentIndex(), 0)
        self.assertEqual(len(dialog.report.rows), 200)
        self.assertEqual(len(dialog.build_report().rows), 325)
        self.assertIn('۲۰۰', dialog.status.text())
        dialog.column_search.setText('شماره برچسب')
        self.assertTrue(dialog.columns.item(0).isHidden())
        self.assertFalse(dialog.columns.item(16).isHidden())
        self.assertEqual(len(dialog.build_report().headers), 25)
        dialog.select_columns(False)
        dialog.columns.item(4).setCheckState(Qt.CheckState.Checked)
        self.assertEqual(sum(r[0] for r in dialog.build_report().rows), sum(i * 1000 + 500 for i in range(1, 326)))
        dialog.close()

    def test_consistent_snapshot_and_batched_cost_loading(self):
        original = self.window.model.rows[0][0]
        expected = calculate(original, self.window.year.value())
        self.assertEqual(self.window.model.rows[0][1], expected)
        original.cost = 999999
        self.db.update_asset(original)
        self.assertNotEqual(list(self.window.report_values('all'))[0][4], 1000499)
        self.window.refresh()
        self.window.wait_for_data()
        self.assertEqual(list(self.window.report_values('all'))[0][4], 1000499)
        batches = list(self.db.iter_asset_batches(100))
        self.assertEqual([len(b) for b in batches], [100, 100, 100, 25])
        self.assertTrue(all(len(a.cost_entries) == 1 for batch in batches for a in batch))

    def test_rapid_refresh_and_close_cancel_threads(self):
        self.window.refresh()
        self.window.year.setValue(1406)
        self.window.wait_for_data()
        self.assertEqual(self.window.reader.year, 1406)
        folder = Path(self.window.job.folder.name)
        self.window.refresh()
        self.assertFalse(folder.exists())
        self.window.close()
        self.assertIsNone(self.window.job)

    def test_export_includes_rows_beyond_preview_and_current_page(self):
        from openpyxl import load_workbook
        w = self.window
        w.table.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        w.go_page(2)
        dialog = ReportDialog(w)
        dialog.select_preset({0, 4})
        path = Path(self.temp.name) / 'complete.xlsx'
        with patch('ui.report_dialog.QFileDialog.getSaveFileName', return_value=(str(path), '')):
            dialog.export('xlsx')
        book = load_workbook(path)
        ws = book.active
        self.assertEqual(ws.cell(329, 1).value, '۰۳۲۵')
        self.assertEqual(ws.cell(331, 2).value, sum(i * 1000 + 500 for i in range(1, 326)))
        book.close()
        with patch('ui.report_dialog.QFileDialog.getSaveFileName', return_value=(str(Path(self.temp.name)/'all.pdf'), '')), \
                patch('services.report_service.export_pdf') as export:
            dialog.export('pdf')
            self.assertEqual(len(export.call_args.args[1].rows), 325)
        dialog.close()

    def test_quick_excel_exports_all_matching_pages(self):
        from openpyxl import load_workbook
        path = Path(self.temp.name) / 'quick.xlsx'
        self.window.table.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        self.window.go_page(3)
        with patch('ui.main_window.QFileDialog.getSaveFileName', return_value=(str(path), '')):
            self.window.export_file()
        book = load_workbook(path)
        self.assertEqual(book.active.cell(329, 1).value, '۰۳۲۵')
        self.assertEqual(book.active.cell(331, 5).value, sum(i * 1000 + 500 for i in range(1, 326)))
        book.close()


if __name__ == '__main__':
    unittest.main()
