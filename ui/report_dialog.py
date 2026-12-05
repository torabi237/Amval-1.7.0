"""انتخاب داده‌ها و ستون‌ها، پیش‌نمایش واقعی صفحات و خروجی گزارش."""
from pathlib import Path

from PyQt6.QtCore import Qt, QSize
from PyQt6.QtPrintSupport import QPrinter, QPrintDialog
from PyQt6.QtWidgets import (
    QAbstractSpinBox, QCheckBox, QComboBox, QDialog, QFrame, QHBoxLayout, QLabel,
    QListWidget, QListWidgetItem, QListView, QTabWidget, QGridLayout, QScrollArea, QMessageBox, QPushButton, QSpinBox, QVBoxLayout, QWidget,
)

from services import io_service, report_service
from core.presentation import fa_number, fa_text
from ui.widgets import PersianFileDialog as QFileDialog
from ui.widgets import PersianLineEdit, page_header, persian_locale
from ui.print_preview import ZoomablePrintPreview


class ReportDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.window = parent
        self.organization = parent.db.get_organization()
        self.report = None
        self.setWindowTitle("گزارش‌ساز دارایی و استهلاک")
        self.resize(1380, 880)
        self.setMinimumSize(1050, 680)
        self.title = PersianLineEdit(f"گزارش دارایی و استهلاک سال {parent.year.value()}")
        self.scope = QComboBox()
        self.scope.addItem("ردیف‌های جدول با جستجو و فیلتر فعلی", "filtered")
        self.scope.addItem("همه دارایی‌ها", "all")
        self.scope.addItem("ردیف‌های انتخاب‌شده در صفحه جاری", "selected")
        self.include_org = QCheckBox("درج مشخصات و لوگوی سازمان")
        self.include_org.setChecked(bool(self.organization.name))
        self.include_org.setEnabled(bool(self.organization.name))
        self.exclude_fully_depreciated = QCheckBox(
            "حذف دارایی‌هایی که ذخیره استهلاک پایان سال قبل آن‌ها برابر بهای تمام‌شده است")
        self.exclude_fully_depreciated.setToolTip(
            "مقایسه مبالغ به ریال کامل انجام می‌شود. بهای تمام‌شده شامل هزینه‌های تکمیلی تا سال گزارش است.")
        self.columns = QListWidget()
        self.columns.setObjectName("ReportColumns")
        self.columns.setViewMode(QListView.ViewMode.IconMode)
        self.columns.setFlow(QListView.Flow.LeftToRight)
        self.columns.setWrapping(True)
        self.columns.setResizeMode(QListView.ResizeMode.Adjust)
        self.columns.setMovement(QListView.Movement.Static)
        self.columns.setGridSize(QSize(285, 72))
        self.columns.setWordWrap(True)
        self.columns.setSpacing(4)
        self.columns.setStyleSheet("QListWidget::item { padding: 12px; } QListWidget::indicator { width: 22px; height: 22px; }")
        self.column_search = PersianLineEdit()
        self.column_search.setPlaceholderText("جستجوی نام ستون…")
        self.column_search.setClearButtonEnabled(True)
        self.column_search.textChanged.connect(self.filter_columns)
        for index, (header, _) in enumerate(io_service.EXPORT_COLUMNS):
            item = QListWidgetItem(header)
            item.setData(Qt.ItemDataRole.UserRole, index)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked)
            self.columns.addItem(item)
        self.columns.hide()
        self.column_boxes = []
        grid_widget = QWidget()
        grid = QGridLayout(grid_widget)
        grid.setContentsMargins(8, 8, 8, 8)
        grid.setSpacing(8)
        for i in range(self.columns.count()):
            box = QCheckBox(self.columns.item(i).text())
            box.setChecked(True)
            box.setMinimumHeight(46)
            box.setToolTip(box.text())
            box.setStyleSheet("QCheckBox { padding: 8px; background: #f7fafc; border: 1px solid #e4ecf4; border-radius: 10px; } QCheckBox:hover { background: #eef4f9; border-color: #cfe0ec; } QCheckBox::indicator { width: 22px; height: 22px; }")
            box.toggled.connect(lambda checked, index=i: self.columns.item(index).setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked))
            self.column_boxes.append(box)
            grid.addWidget(box, i // 4, i % 4)
        for i in range(4):
            grid.setColumnStretch(i, 1)
        grid.setRowStretch(7, 1)
        self.column_area = QScrollArea()
        self.column_area.setWidgetResizable(True)
        self.column_area.setWidget(grid_widget)
        self.column_area.setFrameShape(QFrame.Shape.NoFrame)
        controls = QFrame()
        controls.setObjectName("Card")
        controls.setMinimumWidth(600)
        options = QVBoxLayout(controls)
        options.setContentsMargins(18, 18, 18, 18)
        options.setSpacing(12)
        settings_panel = QFrame()
        settings_panel.setObjectName("Card")
        settings_options = QVBoxLayout(settings_panel)
        settings_options.setContentsMargins(22, 22, 22, 22)
        title = QLabel("تنظیمات گزارش")
        title.setObjectName("SectionTitle")
        settings_options.addWidget(title)
        settings = QHBoxLayout()
        for label, field in (("عنوان گزارش:", self.title), ("داده‌های گزارش:", self.scope)):
            group = QVBoxLayout()
            group.addWidget(QLabel(label))
            group.addWidget(field)
            settings.addLayout(group, 1)
        settings_options.addLayout(settings)
        settings_options.addWidget(self.include_org)
        settings_options.addWidget(self.exclude_fully_depreciated)
        if not self.organization.name:
            note = QLabel("برای درج سربرگ، ابتدا مشخصات سازمان را در پنجره اصلی ثبت کنید.")
            note.setWordWrap(True)
            settings_options.addWidget(note)
        settings_options.addStretch()
        options.addWidget(QLabel("ستون‌های گزارش — برای انتخاب، روی مربع کنار عنوان کلیک کنید:"))
        options.addWidget(self.column_search)
        options.addWidget(self.column_area, 1)
        selection = QHBoxLayout()
        for label, checked in (("انتخاب همه", True), ("حذف انتخاب‌ها", False)):
            button = QPushButton(label)
            button.clicked.connect(lambda _, state=checked: self.select_columns(state))
            selection.addWidget(button)
        for label, indices in (("ستون‌های مالی", {16, 1, 2, 4, 6, 7, 12, 13, 14, 19, 20, 21}),
                               ("برچسب و تحویل‌گیرنده", {16, 1, 17, 18, 22, 23})):
            button = QPushButton(label)
            button.clicked.connect(lambda _, chosen=indices: self.select_preset(chosen))
            selection.addWidget(button)
        self.selection_count = QLabel()
        selection.addWidget(self.selection_count)
        options.addLayout(selection)
        preview_button = QPushButton("به‌روزرسانی پیش‌نمایش")
        preview_button.setProperty("role", "primary")
        preview_button.clicked.connect(self.show_preview)
        options.addWidget(preview_button)
        self.printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        self.preview = ZoomablePrintPreview(self.printer)
        self.preview.paintRequested.connect(self.paint_report)
        self.page = QSpinBox()
        self.page.setLocale(persian_locale())
        self.page.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.page.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.page.setFixedWidth(72)
        self.page.setMinimum(1)
        self.page.valueChanged.connect(self.preview.setCurrentPage)
        self.page_count = QLabel()
        self.preview.previewChanged.connect(self.sync_pages)
        self.tabs = QTabWidget()
        self.tabs.addTab(controls, "انتخاب ستون‌های گزارش")
        self.tabs.addTab(settings_panel, "عنوان، محدوده و سازمان")
        self.tabs.addTab(self.preview, "پیش‌نمایش گزارش")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(14)
        header, _ = page_header("گزارش‌ساز دارایی و استهلاک",
                                "انتخاب ستون‌ها، محدوده داده‌ها و پیش‌نمایش گزارش", "report")
        layout.addWidget(header)
        navigation = QHBoxLayout()
        navigation.addWidget(QLabel("صفحه:"))
        navigation.addWidget(self.page)
        navigation.addWidget(self.page_count)
        self.previous_page = QPushButton("صفحه قبل")
        self.previous_page.clicked.connect(lambda: self.preview.setCurrentPage(self.preview.currentPage() - 1))
        self.next_page = QPushButton("صفحه بعد")
        self.next_page.clicked.connect(lambda: self.preview.setCurrentPage(self.preview.currentPage() + 1))
        navigation.addWidget(self.previous_page)
        navigation.addWidget(self.next_page)
        self.zoom_label = QLabel()
        self.preview.zoomChanged.connect(self.update_zoom_label)
        navigation.addWidget(self.zoom_label)
        for label, action in (("بزرگ‌نمایی +", self.preview.zoomIn),
                              ("بزرگ‌نمایی −", self.preview.zoomOut),
                              ("نمایش کامل صفحه", self.preview.fitInView)):
            button = QPushButton(label)
            button.clicked.connect(lambda _, fn=action: fn())
            navigation.addWidget(button)
        navigation.addStretch()
        preview_navigation = QWidget()
        preview_navigation.setLayout(navigation)
        preview_navigation.hide()
        self.tabs.currentChanged.connect(lambda index: preview_navigation.setVisible(index == 2))
        layout.addWidget(preview_navigation)
        layout.addWidget(self.tabs, 1)
        self.status = QLabel()
        self.status.setObjectName("Muted")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        bar = QHBoxLayout()
        pdf = QPushButton("خروجی پی‌دی‌اف")
        pdf.setProperty("role", "primary")
        pdf.clicked.connect(lambda: self.export("pdf"))
        excel = QPushButton("خروجی اکسل")
        excel.clicked.connect(lambda: self.export("xlsx"))
        self.print_button = QPushButton("چاپ گزارش")
        self.print_button.clicked.connect(self.print_current_report)
        close = QPushButton("بستن")
        close.clicked.connect(self.reject)
        for button in (self.print_button, pdf, excel, close):
            bar.addWidget(button)
        bar.addStretch()
        footer = QFrame()
        footer.setObjectName("DialogFooter")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(12, 10, 12, 10)
        footer_layout.addLayout(bar)
        layout.addWidget(footer)
        self.title.textChanged.connect(self.mark_dirty)
        self.scope.currentIndexChanged.connect(self.mark_dirty)
        self.include_org.toggled.connect(self.mark_dirty)
        self.exclude_fully_depreciated.toggled.connect(self.mark_dirty)
        self.columns.itemChanged.connect(self.mark_dirty)
        self.columns.itemChanged.connect(self.update_selection_count)
        self.update_selection_count()
        self.update_preview()

    def update_selection_count(self, *_):
        count = sum(self.columns.item(i).checkState() == Qt.CheckState.Checked
                    for i in range(self.columns.count()))
        self.selection_count.setText(f"{fa_number(count)} ستون انتخاب شده")
        for i, box in enumerate(self.column_boxes):
            box.blockSignals(True)
            box.setChecked(self.columns.item(i).checkState() == Qt.CheckState.Checked)
            box.blockSignals(False)

    def select_preset(self, indices):
        for i in range(self.columns.count()):
            self.columns.item(i).setCheckState(Qt.CheckState.Checked if i in indices else Qt.CheckState.Unchecked)

    def filter_columns(self, text):
        from core.jalali_util import normalize_text
        tokens = normalize_text(text).split()
        for i in range(self.columns.count()):
            item = self.columns.item(i)
            hidden = not all(token in normalize_text(item.text()) for token in tokens)
            item.setHidden(hidden)
            self.column_boxes[i].setVisible(not hidden)

    def show_preview(self):
        if self.update_preview():
            self.tabs.setCurrentIndex(2)

    def mark_dirty(self, *_):
        self.status.setText("تنظیمات تغییر کرده است؛ پیش‌نمایش را به‌روزرسانی کنید. خروجی با تنظیمات فعلی ساخته می‌شود.")

    def sync_pages(self):
        self.page.blockSignals(True)
        self.page.setMaximum(max(1, self.preview.pageCount()))
        self.page.setValue(max(1, self.preview.currentPage()))
        self.page.blockSignals(False)
        self.page_count.setText(f"از {fa_number(self.preview.pageCount())}")
        self.update_zoom_label(self.preview.zoomFactor())
        self.previous_page.setEnabled(self.preview.currentPage() > 1)
        self.next_page.setEnabled(self.preview.currentPage() < self.preview.pageCount())

    def update_zoom_label(self, factor):
        self.zoom_label.setText(f"بزرگ‌نمایی: {fa_number(factor * 100, decimals=0)}٪")

    def select_columns(self, checked):
        for i in range(self.columns.count()):
            self.columns.item(i).setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)

    def build_report(self, limit=None):
        indices = [i for i in range(self.columns.count())
                   if self.columns.item(i).checkState() == Qt.CheckState.Checked]
        if not indices:
            raise ValueError("حداقل یک ستون برای گزارش انتخاب کنید.")
        scope = self.scope.currentData()
        parent = self.window
        values = list(parent.report_values(scope, limit,
                      exclude_fully_depreciated=self.exclude_fully_depreciated.isChecked()))
        context = {"all": "همه دارایی‌ها", "filtered": "همه نتایج جستجو در تمام صفحات",
                   "selected": "ردیف‌های انتخاب‌شده در صفحه جاری"}[scope]
        context += ' | '+parent.fiscal_report_context()
        if self.exclude_fully_depreciated.isChecked():
            context += " | حذف دارایی‌های با ذخیره پایان سال قبل برابر بهای تمام‌شده"
        if scope != "all":
            if parent.search.text().strip():
                context += " | جستجو: " + parent.search.text().strip()
            if parent.method_filter.currentData():
                context += " | روش: " + parent.method_filter.currentText()
            if parent.class_filter.currentData():
                context += " | سرفصل: " + parent.class_filter.currentText()
        if not values:
            raise ValueError("در محدوده انتخاب‌شده داده‌ای برای گزارش وجود ندارد.")
        return report_service.Report(
            self.title.text().strip() or "گزارش دارایی و استهلاک", parent.year.value(),
            [io_service.EXPORT_COLUMNS[i][0] for i in indices],
            [io_service.EXPORT_COLUMNS[i][1] for i in indices],
            [[row[i] for i in indices] for row in values],
            self.organization if self.include_org.isChecked() else None, context,
        )

    def update_preview(self):
        try:
            report = self.build_report(limit=200)
        except ValueError as error:
            self.report = None
            self.preview.updatePreview()
            self.status.setText(fa_text(error))
            return False
        self.report = report
        report_service.configure_printer(self.printer, len(report.headers))
        self.preview.updatePreview()
        self.preview.fitInView()
        total = self.window.report_count(self.scope.currentData(),
                                        exclude_fully_depreciated=self.exclude_fully_depreciated.isChecked())
        text = f"{fa_number(total)} ردیف | {fa_number(len(report.headers))} ستون | مبالغ به ریال"
        if total > 200:
            text += " | پیش‌نمایش: ۲۰۰ ردیف اول؛ چاپ و خروجی پی‌دی‌اف و اکسل شامل همه ردیف‌هاست."
        self.status.setText(text)
        return True

    def paint_report(self, printer):
        if self.report:
            report_service.print_report(self.report, printer)

    def print_current_report(self):
        if not self.window._ensure_session():
            return False
        try:
            report = self.build_report()
        except ValueError as error:
            self.status.setText(fa_text(error))
            return False
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        report_service.configure_printer(printer, len(report.headers))
        printer.setDocName(report.title)
        dialog = QPrintDialog(printer, self)
        dialog.setWindowTitle("چاپ گزارش دارایی و استهلاک")
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return False
        try:
            report_service.print_report(report, printer)
            if printer.printerState() == QPrinter.PrinterState.Error:
                raise OSError("چاپ گزارش ناموفق بود؛ وضعیت چاپگر را بررسی کنید.")
        except Exception as error:
            QMessageBox.critical(self, "خطا در چاپ گزارش", fa_text(error))
            return False
        self.status.setText(f"گزارش با {fa_number(len(report.rows))} ردیف برای چاپ ارسال شد.")
        return True

    def export(self, extension):
        if not self.update_preview():
            return
        label = "پی‌دی‌اف" if extension == "pdf" else "اکسل"
        path, _ = QFileDialog.getSaveFileName(self, f"ذخیره گزارش {label}",
                                              f"گزارش_{fa_number(self.report.fiscal_year)}.{extension}",
                                              f"{label} (*.{extension})")
        if not path:
            return
        if Path(path).suffix.lower() != "." + extension:
            path += "." + extension
            if Path(path).exists() and QMessageBox.question(
                    self, "جایگزینی فایل", "فایل موجود جایگزین شود؟") != QMessageBox.StandardButton.Yes:
                return
        try:
            complete_report = self.build_report()
            if extension == "pdf":
                report_service.export_pdf(path, complete_report)
            else:
                report_service.export_excel(path, complete_report)
        except Exception as error:
            QMessageBox.critical(self, "خطا در ساخت گزارش", fa_text(error))
            return
        self.status.setText(f"گزارش ذخیره شد: {path}")
