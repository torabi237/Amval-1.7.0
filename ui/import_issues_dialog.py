"""Full, exportable import issues without truncating the list."""
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QMessageBox, QPlainTextEdit, QVBoxLayout

from core.presentation import fa_text
from services.io_service import export_import_errors
from ui.widgets import PersianFileDialog, action_button, fit_to_screen, page_header, section_card


class ImportIssuesDialog(QDialog):
    def __init__(self, summary, errors, parent=None, *, review_available=False):
        super().__init__(parent)
        self.review_requested = False
        self.errors = list(errors)
        self.setWindowTitle('نتیجه ورود و ردیف‌های نیازمند بررسی')
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.resize(900, 660)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(12)
        header, _ = page_header(
            'نتیجه ورود اطلاعات',
            (('ردیف‌های ناقص داخل برنامه ذخیره شده‌اند. از بخش «نواقص ورود» آن‌ها را اصلاح و تکمیل کنید. '
              if review_available else '') +
             'شماره سطرها مربوط به فایل اکسل است؛ ردیف اول سرستون‌هاست.'), 'import')
        layout.addWidget(header)
        label = QLabel(fa_text(summary))
        label.setWordWrap(True)
        layout.addWidget(label)
        card, card_layout = section_card('ردیف‌های نیازمند بررسی', name='file')
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setPlainText(fa_text('\n'.join(self.errors)))
        card_layout.addWidget(self.details)
        layout.addWidget(card, 1)
        layout.addWidget(action_button('ذخیره فهرست اشکالات در اکسل', self.save_errors))
        if review_available:
            layout.addWidget(action_button('اصلاح نواقص در برنامه', self.request_review))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText('بستن')
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        fit_to_screen(self)

    def request_review(self):
        self.review_requested = True
        self.accept()

    def save_errors(self):
        path, _ = PersianFileDialog.getSaveFileName(self, 'ذخیره فهرست اشکالات', 'اشکالات_ورود.xlsx', 'اکسل (*.xlsx)')
        if not path:
            return
        try:
            export_import_errors(path, self.errors)
        except Exception as error:
            QMessageBox.warning(self, 'ذخیره فهرست اشکالات', fa_text(error))
