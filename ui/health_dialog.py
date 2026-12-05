"""پنجره بررسی سلامت و تطبیق داده‌ها؛ اسکن در رشته جداگانه تا رابط قفل نشود."""
from __future__ import annotations

from pathlib import Path
import sqlite3

from PyQt6.QtCore import QThread, Qt, pyqtSignal
from PyQt6.QtGui import QBrush, QColor
from PyQt6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QFrame, QHBoxLayout, QLabel, QMessageBox,
    QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from core.presentation import fa_number, fa_text
from services.health_service import SEVERITY_LABELS, HealthService
from services.report_service import Report, export_excel
from ui.widgets import PersianFileDialog as QFileDialog
from ui.widgets import action_button, page_header, section_card

ROW_COLORS = {"critical": QColor("#fdecec"), "warning": QColor("#fff6e5")}


class HealthJob(QThread):
    succeeded = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, path, year, parent=None):
        super().__init__(parent)
        self.path = path
        self.year = year

    def run(self):
        connection = None
        try:
            connection = sqlite3.connect(Path(self.path).resolve().as_uri() + "?mode=ro", uri=True)
            connection.row_factory = sqlite3.Row
            self.succeeded.emit(HealthService(connection, self.year).scan())
        except Exception as error:  # noqa: BLE001 — متن خطا به کاربر نمایش داده می‌شود.
            self.failed.emit(str(error))
        finally:
            if connection is not None:
                connection.close()


class HealthDialog(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.result = None
        self.job = None
        self.setWindowTitle("بررسی سلامت و تطبیق داده‌ها")
        self.resize(1120, 680)
        self.setMinimumSize(860, 520)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(14)

        header, _ = page_header(
            "بررسی سلامت و تطبیق داده‌ها",
            "این بررسی فقط می‌خواند و چیزی را تغییر نمی‌دهد. تراز «بهای تمام‌شده = ذخیره + ارزش دفتری»، "
            "کف ارزش اسقاط، مبلغ و نرخ‌های نامعتبر، لایه‌های هزینه، شماره برچسب تکراری و جمع‌های سال بسته‌شده کنترل می‌شوند.",
            "check")
        layout.addWidget(header)

        filters = QHBoxLayout()
        self.summary = QLabel("در حال آماده‌سازی…")
        self.summary.setObjectName("SectionTitle")
        filters.addWidget(self.summary)
        filters.addStretch()
        filters.addWidget(QLabel("نمایش:"))
        self.severity_filter = QComboBox()
        self.severity_filter.addItem("همه موارد", "")
        self.severity_filter.addItem("فقط خطاها", "critical")
        self.severity_filter.addItem("فقط هشدارها", "warning")
        self.severity_filter.addItem("فقط اطلاعات", "info")
        self.severity_filter.currentIndexChanged.connect(self._fill_table)
        filters.addWidget(self.severity_filter)
        layout.addLayout(filters)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["شدت", "کد دارایی", "موضوع", "جزئیات"])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setWordWrap(True)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(44)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        header = self.table.horizontalHeader()
        header.setStretchLastSection(True)
        header.resizeSection(0, 90)
        header.resizeSection(1, 130)
        header.resizeSection(2, 240)
        card, card_layout = section_card("موارد بررسی‌شده", name="search")
        card_layout.addWidget(self.table)
        layout.addWidget(card, 1)

        self.status = QLabel("سال مالی انتخاب‌شده در پنجره اصلی مبنای بررسی است.")
        self.status.setObjectName("Muted")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        actions = QHBoxLayout()
        self.scan_button = action_button("بررسی مجدد", self.scan, "search", "primary")
        self.export_button = action_button("خروجی اکسل", self.export, "export")
        actions.addWidget(self.scan_button)
        actions.addWidget(self.export_button)
        actions.addStretch()
        actions.addWidget(action_button("بستن", self.reject))
        footer = QFrame()
        footer.setObjectName("DialogFooter")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(12, 10, 12, 10)
        footer_layout.addLayout(actions)
        layout.addWidget(footer)
        self.scan()

    def scan(self):
        if self.job:
            return
        self.scan_button.setEnabled(False)
        self.export_button.setEnabled(False)
        self.summary.setText("در حال بررسی…")
        self.status.setText("محاسبه و کنترل ردیف‌ها؛ برای داده‌های زیاد چند لحظه طول می‌کشد.")
        if self.window.db.path == ":memory:":
            try:
                self._show(HealthService(self.window.db.conn, self.window.year.value()).scan())
            except Exception as error:  # noqa: BLE001
                self._failed(str(error))
            return
        self.job = HealthJob(self.window.db.path, self.window.year.value(), self)
        self.job.succeeded.connect(self._show)
        self.job.failed.connect(self._failed)
        self.job.finished.connect(self._finished)
        self.job.start()

    def _finished(self):
        job, self.job = self.job, None
        if job:
            job.deleteLater()
        self.scan_button.setEnabled(True)
        self.export_button.setEnabled(self.result is not None)

    def _failed(self, error):
        self.result = None
        self.summary.setText("بررسی انجام نشد")
        self.status.setText(fa_text(error))
        self.scan_button.setEnabled(True)
        self.export_button.setEnabled(False)

    def _show(self, result):
        self.result = result
        self.summary.setText(
            f"سال مالی {fa_number(result.year)} — {fa_number(result.asset_count)} دارایی بررسی شد: "
            f"{fa_number(result.count('critical'))} خطا، {fa_number(result.count('warning'))} هشدار، "
            f"{fa_number(result.count('info'))} اطلاع")
        self._fill_table()
        self.status.setText(
            "موردی برای اصلاح پیدا نشد." if not result.findings else
            "ردیف‌های قرمز نیازمند اصلاح‌اند؛ پیش از اصلاح، از اطلاعات بک‌آپ تهیه کنید.")
        self.scan_button.setEnabled(True)
        self.export_button.setEnabled(True)

    def _visible(self):
        if not self.result:
            return []
        severity = self.severity_filter.currentData()
        return [item for item in self.result.findings if not severity or item.severity == severity]

    def _fill_table(self):
        findings = self._visible()
        self.table.setRowCount(len(findings))
        for row, item in enumerate(findings):
            for column, text in enumerate((SEVERITY_LABELS.get(item.severity, item.severity),
                                           item.asset_code, item.title, item.message)):
                cell = QTableWidgetItem(fa_text(str(text)))
                cell.setTextAlignment(Qt.AlignmentFlag.AlignCenter if column < 2
                                      else Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if item.severity in ROW_COLORS:
                    cell.setBackground(QBrush(ROW_COLORS[item.severity]))
                self.table.setItem(row, column, cell)
        self.table.resizeRowsToContents()

    def export(self):
        if not self.result or not self.result.findings:
            QMessageBox.information(self, "خروجی سلامت داده", "موردی برای خروجی وجود ندارد.")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "ذخیره گزارش سلامت داده",
            f"سلامت_داده_{fa_number(self.result.year)}.xlsx", "اکسل (*.xlsx)")
        if not path:
            return
        try:
            report = Report(
                "گزارش سلامت و تطبیق داده‌ها", self.result.year,
                ["شدت", "کد دارایی", "موضوع", "جزئیات"], ["text", "text", "text", "text"],
                [[SEVERITY_LABELS.get(item.severity, item.severity), item.asset_code,
                  item.title, item.message] for item in self._visible()],
                self.window.db.get_organization(),
                f"{fa_number(self.result.asset_count)} دارایی بررسی شد | "
                f"{fa_number(self.result.count('critical'))} خطا و "
                f"{fa_number(self.result.count('warning'))} هشدار")
            export_excel(path, report)
        except Exception as error:  # noqa: BLE001
            QMessageBox.critical(self, "خطا در ذخیره فایل",
                                 fa_text(f"{error}\n(اگر فایل در اکسل باز است آن را ببندید.)"))
            return
        self.status.setText(f"ذخیره شد: {path}")

    def reject(self):
        if self.job:
            self.status.setText("بررسی در حال پایان است؛ لطفاً لحظه‌ای صبر کنید…")
            return
        super().reject()
