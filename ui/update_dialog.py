from PyQt6.QtWidgets import QApplication, QDialog, QFrame, QHBoxLayout, QLabel, QMessageBox, QVBoxLayout
from PyQt6.QtCore import Qt
from core.product import VERSION
from core.presentation import fa_text
from services.update_service import UpdateError, UpdateService
from ui.widgets import action_button, page_header, section_card, PersianFileDialog


class UpdateDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.prepared = None
        self.setWindowTitle("به‌روزرسانی برنامه")
        self.resize(720, 470)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(12)
        header, _ = page_header(
            "به‌روزرسانی برنامه اموال",
            "فایل به‌روزرسانی امضاشده سمین افزار با پسوند amval-update را انتخاب کنید. پس از بررسی امضا و تأیید شما، "
            "از بانک بک‌آپ ایمنی گرفته می‌شود؛ برنامه بسته و ستاپ نسخه جدید اجرا می‌شود.", "import")
        layout.addWidget(header)
        info, info_layout = section_card("نسخه نصب‌شده", name="file")
        current = QLabel("نسخه فعلی: " + fa_text(VERSION))
        current.setObjectName("Muted")
        info_layout.addWidget(current)
        info_layout.addWidget(QLabel("اطلاعات، حساب‌ها و مجوز دستگاه در به‌روزرسانی حفظ می‌شوند."))
        layout.addWidget(info)
        status_card, status_layout = section_card("نتیجه بررسی بسته", name="check")
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        status_layout.addWidget(self.status)
        layout.addWidget(status_card, 1)
        buttons = QHBoxLayout()
        buttons.addWidget(action_button("انتخاب بسته به‌روزرسانی", self.choose_package, "import", "primary"))
        buttons.addStretch()
        buttons.addWidget(action_button("بستن", self.reject))
        footer = QFrame()
        footer.setObjectName("DialogFooter")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(12, 10, 12, 10)
        footer_layout.addLayout(buttons)
        layout.addWidget(footer)

    def choose_package(self):
        path, _ = PersianFileDialog.getOpenFileName(self, "بسته به‌روزرسانی سمین افزار", "", "بسته اموال (*.amval-update)")
        if not path:
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            prepared = UpdateService().prepare(path)
        except UpdateError as error:
            self.status.setText(str(error))
            QMessageBox.warning(self, "بسته پذیرفته نشد", str(error))
            return
        finally:
            QApplication.restoreOverrideCursor()
        self.status.setText("نسخه جدید: " + fa_text(prepared.version))
        if QMessageBox.question(self, "نصب نسخه جدید",
                f"نسخه {fa_text(prepared.version)} پس از تهیه بک‌آپ و بستن برنامه نصب شود؟",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            self.prepared = prepared
            self.accept()
