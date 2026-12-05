"""Choose information absent from the single-sheet accounting export."""
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QDialogButtonBox,
    QHBoxLayout, QLabel, QLineEdit, QTableWidget, QTableWidgetItem, QVBoxLayout)

from core.asset_catalog import ASSET_GROUPS
from core.depreciation import METHOD_LABELS, METHOD_SL
from core.presentation import fa_text
from ui.widgets import action_button, fit_to_screen, page_header


class AccountingImportDialog(QDialog):
    def __init__(self, rows, parent=None):
        super().__init__(parent)
        self.rows = rows
        self.setWindowTitle('تکمیل مشخصات فایل حسابداری')
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.resize(1100, 740)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(12)
        header, _ = page_header(
            'تکمیل مشخصات فایل حسابداری',
            'فایل ۱۱ ستونی گروه و روش استهلاک ندارد؛ آن‌ها را بررسی کنید. زمین و امتیازات و حقوق غیرمشمول‌اند. '
            'شناسه ورود از کد حساب ساخته می‌شود. مشخصات قبلی و تحویل‌گیرنده در ورود مجدد حفظ می‌شوند.', 'import')
        layout.addWidget(header)
        self.search = QLineEdit()
        self.search.setPlaceholderText('جستجوی حساب یا شرح دارایی…')
        layout.addWidget(self.search)
        tools = QHBoxLayout()
        self.bulk_group = self.group_combo()
        self.bulk_method = self.method_combo()
        tools.addWidget(self.bulk_group)
        tools.addWidget(action_button('اعمال گروه به انتخاب‌ها', self.apply_group))
        tools.addWidget(self.bulk_method)
        tools.addWidget(action_button('اعمال روش به انتخاب‌ها', self.apply_method))
        layout.addLayout(tools)
        self.table = QTableWidget(len(rows), 6)
        self.table.setHorizontalHeaderLabels(['حساب', 'شرح دارایی', 'عمر مفید', 'نرخ', 'گروه دارایی', 'روش استهلاک'])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        for index, row in enumerate(rows):
            for column, key in enumerate(('account', 'title', 'life', 'rate')):
                self.table.setItem(index, column, QTableWidgetItem(fa_text(row[key])))
            existing = row['existing']
            group = self.group_combo(existing.asset_group if existing else 'unclassified')
            method = self.method_combo(existing.method if existing else METHOD_SL)
            self.table.setCellWidget(index, 4, group)
            self.table.setCellWidget(index, 5, method)
            group.currentIndexChanged.connect(lambda _, i=index: self.sync_method(i))
            self.sync_method(index)
            self.table.setRowHeight(index, 40)
        self.table.setColumnWidth(0, 145)
        self.table.setColumnWidth(1, 310)
        self.table.setColumnWidth(4, 220)
        self.table.setColumnWidth(5, 165)
        layout.addWidget(self.table)
        hint = QLabel('برای اعمال گروهی، ردیف‌ها را با Ctrl یا Shift انتخاب کنید؛ Ctrl+A همه ردیف‌های قابل مشاهده را انتخاب می‌کند.')
        hint.setWordWrap(True)
        hint.setObjectName('Muted')
        layout.addWidget(hint)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText('بررسی و ادامه ورود')
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('انصراف')
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.search.textChanged.connect(self.filter_rows)
        fit_to_screen(self)

    @staticmethod
    def group_combo(value='unclassified'):
        combo = QComboBox()
        for key, (_, label, _) in ASSET_GROUPS.items():
            combo.addItem(label, key)
        combo.setCurrentIndex(combo.findData(value))
        return combo

    @staticmethod
    def method_combo(value=METHOD_SL):
        combo = QComboBox()
        for key, label in METHOD_LABELS.items():
            combo.addItem(label, key)
        combo.setCurrentIndex(combo.findData(value))
        return combo

    def sync_method(self, row):
        group = self.table.cellWidget(row, 4).currentData()
        self.table.cellWidget(row, 5).setEnabled(ASSET_GROUPS[group][2])

    def filter_rows(self, text):
        from core.jalali_util import normalize_text
        query = normalize_text(text)
        for index, row in enumerate(self.rows):
            self.table.setRowHidden(index, query not in normalize_text(row['account'] + ' ' + row['title']))

    def apply_value(self, column, value):
        rows = {item.row() for item in self.table.selectionModel().selectedRows()}
        for row in rows:
            if not self.table.isRowHidden(row):
                combo = self.table.cellWidget(row, column)
                if combo.isEnabled():
                    combo.setCurrentIndex(combo.findData(value))

    def apply_group(self):
        self.apply_value(4, self.bulk_group.currentData())

    def apply_method(self):
        self.apply_value(5, self.bulk_method.currentData())

    def choices(self):
        return {row['account']: {'group': self.table.cellWidget(index, 4).currentData(),
                                'method': self.table.cellWidget(index, 5).currentData()}
                for index, row in enumerate(self.rows)}
