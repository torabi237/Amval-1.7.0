"""Report filters, complete printing and wheel zoom; never sends to a physical printer."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PyQt6.QtCore import QPoint, QPointF, Qt, QItemSelectionModel
from PyQt6.QtGui import QWheelEvent
from PyQt6.QtPrintSupport import QPrinter
from PyQt6.QtWidgets import QApplication, QDialog, QGraphicsView
from openpyxl import load_workbook

from core.depreciation import Asset, CostEntry
from database.db_manager import DatabaseManager
from services.asset_pages import fully_depreciated_at_opening
from ui.main_window import MainWindow
from ui.report_dialog import ReportDialog
from ui.theme import apply_theme


class ReportOptionsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        apply_theme(cls.app)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = DatabaseManager(':memory:')
        assets = [Asset(f'A{i:03}', 'مستهلک', '1404/01/01', '1404/01/01', 1000,
                        prior_depreciation=1000, useful_life=1, asset_group='office')
                  for i in range(220)]
        assets += [Asset(f'B{i:03}', 'فعال', '1404/01/01', '1404/01/01', 1000,
                         prior_depreciation=200, useful_life=5, asset_group='office')
                   for i in range(205)]
        assets += [Asset('C-upgrade', 'ارتقای جدید', '1404/01/01', '1404/01/01', 1000,
                         prior_depreciation=1000, useful_life=1, asset_group='software',
                         cost_entries=[CostEntry('upgrade', 'هزینه جدید', '1405/02/16', 500, useful_life=5)]),
                   Asset('D-land', 'زمین', '1404/01/01', '1404/01/01', 1000, asset_group='land'),
                   Asset('E-salvage', 'ارزش اسقاط', '1404/01/01', '1404/01/01', 1000, salvage=100,
                         prior_depreciation=900, useful_life=1, asset_group='office')]
        self.db.upsert_many(assets, False)
        self.window = MainWindow(self.db)
        self.window.wait_for_data()
        self.window.year.setValue(1405)
        self.window.wait_for_data()
        self.window.table.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        self.dialog = ReportDialog(self.window)

    def tearDown(self):
        self.dialog.close()
        self.window.close()
        self.db.close()
        self.temp.cleanup()

    def test_optional_filter_precedes_preview_limit_and_updates_counts_totals(self):
        d = self.dialog
        self.assertFalse(d.exclude_fully_depreciated.isChecked())
        self.assertEqual(len(d.build_report().rows), 428)
        d.exclude_fully_depreciated.setChecked(True)
        self.assertTrue(d.update_preview())
        self.assertEqual(len(d.report.rows), 200)
        self.assertEqual(d.report.rows[0][0], 'B000')
        full = d.build_report()
        self.assertEqual(len(full.rows), 208)
        self.assertEqual(full.totals()[4], 208500)
        self.assertEqual({r[0] for r in full.rows if r[0].startswith(('C', 'D', 'E'))},
                         {'C-upgrade', 'D-land', 'E-salvage'})
        self.assertIn('۲۰۸ ردیف', d.status.text())
        d.select_preset({1})
        self.assertEqual(len(d.build_report().rows), 208)  # Filtering does not depend on selected columns.
        d.exclude_fully_depreciated.setChecked(False)
        self.assertEqual(len(d.build_report().rows), 428)

    def test_scopes_and_filter_that_removes_all_selected_rows(self):
        d, w = self.dialog, self.window
        d.exclude_fully_depreciated.setChecked(True)
        w.search.setText('مستهلک')
        with self.assertRaises(ValueError):
            d.build_report()
        d.scope.setCurrentIndex(1)
        self.assertEqual(len(d.build_report().rows), 208)
        d.scope.setCurrentIndex(2)
        w.table.selectionModel().select(w.proxy.index(0, 0),
            QItemSelectionModel.SelectionFlag.ClearAndSelect | QItemSelectionModel.SelectionFlag.Rows)
        self.assertEqual(w.report_count('selected', True), 0)
        self.assertFalse(d.update_preview())
        with patch('ui.report_dialog.QPrintDialog') as print_dialog:
            self.assertFalse(d.print_current_report())
            print_dialog.assert_not_called()
        w.search.setText('فعال')
        w.table.selectionModel().select(w.proxy.index(0, 0),
            QItemSelectionModel.SelectionFlag.ClearAndSelect | QItemSelectionModel.SelectionFlag.Rows)
        self.assertEqual(w.report_count('selected', True), 1)
        self.assertEqual(len(d.build_report().rows), 1)

    def test_filter_in_excel_and_complete_pdf_output(self):
        d = self.dialog
        d.exclude_fully_depreciated.setChecked(True)
        d.select_preset({0, 4})
        path = Path(self.temp.name) / 'filtered.xlsx'
        with patch('ui.report_dialog.QFileDialog.getSaveFileName', return_value=(str(path), '')):
            d.export('xlsx')
        book = load_workbook(path)
        ws = book.active
        codes = [ws.cell(row, 1).value for row in range(5, 213)]
        self.assertFalse(any(code.startswith('A') for code in codes))
        self.assertEqual(ws.cell(214, 2).value, 208500)
        book.close()
        with patch('ui.report_dialog.QFileDialog.getSaveFileName', return_value=(str(Path(self.temp.name)/'filtered.pdf'), '')), \
                patch('services.report_service.export_pdf') as export:
            d.export('pdf')
            self.assertEqual(len(export.call_args.args[1].rows), 208)

    def test_print_dialog_cancel_and_complete_print_using_pdf_printer(self):
        d = self.dialog
        d.exclude_fully_depreciated.setChecked(True)
        d.select_preset({0, 4})
        with patch('ui.report_dialog.QPrintDialog.exec', return_value=QDialog.DialogCode.Rejected), \
                patch('services.report_service.print_report') as render:
            self.assertFalse(d.print_current_report())
            render.assert_not_called()
        path = Path(self.temp.name) / 'printed.pdf'
        def accept_pdf(dialog):
            printer = dialog.printer()
            printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
            printer.setOutputFileName(str(path))
            return QDialog.DialogCode.Accepted
        from services.report_service import print_report
        with patch('ui.report_dialog.QPrintDialog.exec', accept_pdf), \
                patch('services.report_service.print_report', wraps=print_report) as render:
            self.assertTrue(d.print_current_report())
            self.assertEqual(len(render.call_args.args[0].rows), 208)
        self.assertTrue(path.read_bytes().startswith(b'%PDF'))
        self.assertGreater(path.stat().st_size, 3000)
        self.assertIn('۲۰۸ ردیف', d.status.text())

    def test_wheel_zoom_on_actual_viewport_and_zoom_limits(self):
        d = self.dialog
        d.show_preview()
        d.show()
        self.app.processEvents()
        preview = d.preview
        viewport = preview.findChildren(QGraphicsView)[0].viewport()
        preview.setZoomFactor(1.0)
        def wheel(amount=120, pixels=0):
            event = QWheelEvent(QPointF(100, 100), QPointF(100, 100), QPoint(0, pixels), QPoint(0, amount),
                                Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                                Qt.ScrollPhase.NoScrollPhase, False)
            QApplication.sendEvent(viewport, event)
        wheel()
        self.assertGreater(preview.zoomFactor(), 1.0)
        self.assertIn('۱۱۵', d.zoom_label.text())
        wheel(-120)
        self.assertAlmostEqual(preview.zoomFactor(), 1.0)
        wheel(0, 60)
        self.assertGreater(preview.zoomFactor(), 1.0)
        preview.setZoomFactor(preview.MAX_ZOOM)
        wheel()
        self.assertEqual(preview.zoomFactor(), preview.MAX_ZOOM)
        preview.setZoomFactor(preview.MIN_ZOOM)
        wheel(-120)
        self.assertEqual(preview.zoomFactor(), preview.MIN_ZOOM)
        preview.fitInView()
        self.assertGreater(preview.zoomFactor(), preview.MIN_ZOOM)

    def test_rial_rounding_and_invalid_or_future_rows_are_not_hidden(self):
        row = [None] * 25
        row[4], row[6], row[7] = 1000, 999.9999999, 0
        self.assertTrue(fully_depreciated_at_opening(row))
        row[6] = 999.4
        self.assertFalse(fully_depreciated_at_opening(row))
        row[6], row[7] = 1000, None
        self.assertFalse(fully_depreciated_at_opening(row))
        row[4], row[6], row[7] = 0, 0, 0
        self.assertFalse(fully_depreciated_at_opening(row))


if __name__ == '__main__':
    unittest.main()
