from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QApplication, QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
                             QMessageBox, QVBoxLayout)
from core.product import COPYRIGHT, PUBLISHER, VERSION
from core.presentation import fa_text
from services.license_service import LicenseError
from ui.widgets import action_button, page_header, section_card, PersianFileDialog


class LicenseDialog(QDialog):
    def __init__(self, service, parent=None, mandatory=False):
        super().__init__(parent)
        self.service = service
        self.mandatory = mandatory
        self.setWindowTitle("فعال‌سازی و مجوز برنامه")
        self.resize(740, 520)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 24, 26, 22)
        layout.setSpacing(12)
        header, _ = page_header(
            "فعال‌سازی برنامه اموال",
            "کد دستگاه را برای سمین افزار ارسال کنید و فایل مجوز امضاشده دریافتی را وارد کنید. فعال‌سازی به اینترنت نیاز ندارد.",
            "logo")
        layout.addWidget(header)
        device, device_layout = section_card("شناسه دستگاه", "این کد را همراه درخواست مجوز ارسال کنید.", "file")
        layout.addWidget(device)
        self.code = QLineEdit()
        self.code.setReadOnly(True)
        self.code.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        try:
            self.code.setText(service.fingerprint)
        except LicenseError as error:
            self.code.setText(str(error))
        device_layout.addWidget(self.code)
        device_layout.addWidget(action_button("کپی کد دستگاه", lambda: QApplication.clipboard().setText(self.code.text())))
        status_card, status_layout = section_card("وضعیت مجوز", name="check")
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        self.status.setObjectName("Muted")
        status_layout.addWidget(self.status)
        layout.addWidget(status_card, 1)
        version = QLabel(f"نسخه {fa_text(VERSION)} | {PUBLISHER}\n{COPYRIGHT}")
        version.setObjectName("Muted")
        layout.addWidget(version)
        buttons = QHBoxLayout()
        buttons.addWidget(action_button("ورود فایل مجوز", self.import_license, "import", "primary"))
        buttons.addStretch()
        self.continue_button = action_button("ادامه" if mandatory else "بستن", self.accept)
        buttons.addWidget(self.continue_button)
        if mandatory:
            buttons.addWidget(action_button("خروج", self.reject))
        footer = QFrame()
        footer.setObjectName("DialogFooter")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(12, 10, 12, 10)
        footer_layout.addLayout(buttons)
        layout.addWidget(footer)
        self.refresh()

    def refresh(self):
        try:
            payload = self.service.current()
            period = fa_text(payload["expires_at"]) if payload["expires_at"] else "دائمی"
            self.status.setText(f"مجوز معتبر\nدارنده: {payload['customer']}\nشناسه: {payload['license_id']}\nاعتبار: {period}")
            self.continue_button.setEnabled(True)
        except LicenseError as error:
            self.status.setText(str(error))
            self.continue_button.setEnabled(not self.mandatory)

    def accept(self):
        if self.mandatory:
            try:
                self.service.require_valid()
            except LicenseError:
                self.refresh()
                return
        super().accept()

    def import_license(self):
        path, _ = PersianFileDialog.getOpenFileName(self, "انتخاب مجوز سمین افزار", "", "فایل مجوز (*.amval-license *.json)")
        if path:
            try:
                self.service.install(path)
                self.refresh()
            except LicenseError as error:
                QMessageBox.warning(self, "مجوز پذیرفته نشد", str(error))
