"""Persian publisher GUI, with permanent or Jalali-date expiration."""
from datetime import datetime, time, timedelta
from pathlib import Path
import re
import uuid

import jdatetime
from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import QApplication, QComboBox, QFormLayout, QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMessageBox, QSpinBox, QVBoxLayout, QWidget
from core.presentation import fa_text
from core.product import PUBLISHER
from publisher_tools.issuer_service import LicenseIssuer, PublisherError, normalize_device, publisher_directory
from ui.widgets import PersianFileDialog, PersianLineEdit, action_button, persian_locale


class PublisherWindow(QWidget):
    def __init__(self, issuer=None, output_directory=None):
        super().__init__()
        self.issuer = issuer or LicenseIssuer()
        self.output_directory = Path(output_directory) if output_directory else publisher_directory() / "release/licenses"
        self.last_saved = None
        self.setWindowTitle("صدور مجوز برنامه اموال — سمین افزار")
        self.resize(860, 760)
        self.setMinimumSize(730, 690)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(16)
        heading = QLabel("صدور مجوز برنامه اموال")
        heading.setObjectName("PageTitle")
        layout.addWidget(heading)
        description = QLabel("کد دستگاه را از مشتری دریافت کنید، نام سازمان و نوع اعتبار را وارد کنید و فایل مجوز را بسازید.")
        description.setWordWrap(True)
        description.setObjectName("Muted")
        layout.addWidget(description)
        card = QFrame()
        card.setObjectName("Card")
        form = QFormLayout(card)
        form.setContentsMargins(22, 20, 22, 20)
        form.setVerticalSpacing(18)
        self.customer = PersianLineEdit()
        self.customer.setMaxLength(200)
        self.customer.setPlaceholderText("نام مشتری یا سازمان")
        form.addRow("دارنده مجوز", self.customer)
        device_row = QHBoxLayout()
        self.device = QLineEdit()
        self.device.setMaxLength(512)
        self.device.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.device.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignAbsolute)
        self.device.setStyleSheet("font-size: 10pt;")
        self.device.setPlaceholderText("کد ۶۴ نویسه‌ای دستگاه مشتری")
        device_row.addWidget(self.device, 1)
        device_row.addWidget(action_button("چسباندن کد", self.paste_device))
        form.addRow("کد دستگاه", device_row)
        self.validity = QComboBox()
        self.validity.addItem("دائمی", "permanent")
        self.validity.addItem("تا پایان تاریخ شمسی مشخص", "dated")
        form.addRow("اعتبار مجوز", self.validity)
        self.date_widget = QWidget()
        date_row = QHBoxLayout(self.date_widget)
        date_row.setContentsMargins(0, 0, 0, 0)
        self.year = QSpinBox()
        self.year.setRange(1300, 1700)
        self.month = QSpinBox()
        self.month.setRange(1, 12)
        self.day = QSpinBox()
        self.day.setRange(1, 31)
        for label, widget in (("سال", self.year), ("ماه", self.month), ("روز", self.day)):
            widget.setLocale(persian_locale())
            date_row.addWidget(QLabel(label))
            date_row.addWidget(widget)
        future = jdatetime.date.fromgregorian(date=datetime.now().date() + timedelta(days=365))
        self.year.setValue(future.year)
        self.month.setValue(future.month)
        self.day.setValue(future.day)
        self.year.valueChanged.connect(self.update_days)
        self.month.valueChanged.connect(self.update_days)
        self.update_days()
        form.addRow("پایان اعتبار", self.date_widget)
        note = QLabel("اعتبار مدت‌دار تا پایان روز انتخاب‌شده به وقت همین سیستم محاسبه می‌شود.")
        note.setObjectName("Muted")
        note.setWordWrap(True)
        form.addRow(note)
        self.validity.currentIndexChanged.connect(self.update_validity)
        self.update_validity()
        layout.addWidget(card)
        key_row = QHBoxLayout()
        self.key_status = QLabel()
        self.key_status.setTextFormat(Qt.TextFormat.PlainText)
        self.key_status.setWordWrap(True)
        key_row.addWidget(self.key_status, 1)
        key_row.addWidget(action_button("انتخاب کلید ناشر", self.choose_key))
        layout.addLayout(key_row)
        recovery_row = QHBoxLayout()
        self.backup_key_button = action_button("بک‌آپ قابل انتقال کلید", self.export_key_backup, "export")
        recovery_row.addWidget(self.backup_key_button)
        recovery_row.addWidget(action_button("باز کردن بک‌آپ کلید با رمز", self.unlock_key_backup, "import"))
        layout.addLayout(recovery_row)
        recovery_note = QLabel("برای استفاده روی رایانه دیگر، اکنون بک‌آپ رمزگذاری‌شده کلید بگیرید و همراه ابزار در محل امن نگه دارید. رمز را جداگانه حفظ کنید.")
        recovery_note.setWordWrap(True)
        recovery_note.setObjectName("Muted")
        layout.addWidget(recovery_note)
        self.status = QLabel("فایل مجوز ساخته‌شده را برای مشتری ارسال کنید تا در فرم فعال‌سازی وارد کند.")
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.status, 1)
        buttons = QHBoxLayout()
        self.generate_button = action_button("ساخت و ذخیره فایل مجوز", self.generate, "export", "primary")
        buttons.addWidget(self.generate_button)
        self.folder_button = action_button("باز کردن پوشه خروجی", self.open_output)
        self.folder_button.setEnabled(False)
        buttons.addWidget(self.folder_button)
        buttons.addStretch()
        buttons.addWidget(action_button("بستن", self.close))
        layout.addLayout(buttons)
        notice = QLabel(f"ابزار مخصوص ناشر: {PUBLISHER} — این ابزار و کلید ناشر را برای مشتری ارسال نکنید.")
        notice.setObjectName("Muted")
        notice.setWordWrap(True)
        layout.addWidget(notice)
        self.refresh_key()

    def update_days(self):
        month = self.month.value()
        maximum = 31 if month <= 6 else 30 if month <= 11 else 30 if jdatetime.date(self.year.value(), 1, 1).isleap() else 29
        self.day.setMaximum(maximum)

    def update_validity(self):
        self.date_widget.setEnabled(self.validity.currentData() == "dated")

    def expiry(self):
        if self.validity.currentData() == "permanent":
            return None
        date = jdatetime.date(self.year.value(), self.month.value(), self.day.value()).togregorian()
        return datetime.combine(date + timedelta(days=1), time.min).astimezone().isoformat()

    def paste_device(self):
        self.device.setText(QApplication.clipboard().text())

    def refresh_key(self):
        try:
            self.issuer.check_key()
            self.key_status.setText("بک‌آپ کلید برای این نشست باز شده است؛ آماده صدور مجوز." if self.issuer._session_key is not None else
                                   "کلید سمین افزار معتبر است؛ ابزار آماده صدور مجوز است.")
            self.generate_button.setEnabled(True)
            self.backup_key_button.setEnabled(True)
        except PublisherError as error:
            self.key_status.setText(str(error))
            self.generate_button.setEnabled(False)
            self.backup_key_button.setEnabled(False)

    def export_key_backup(self):
        password, accepted = QInputDialog.getText(self, "رمز بک‌آپ کلید ناشر",
            "رمزی با حداقل ۱۲ نویسه تعیین کنید. برای استفاده روی رایانه دیگر همین رمز لازم است.", QLineEdit.EchoMode.Password)
        if not accepted:
            return
        confirmation, accepted = QInputDialog.getText(self, "تکرار رمز", "رمز بک‌آپ را دوباره وارد کنید:", QLineEdit.EchoMode.Password)
        if not accepted:
            return
        if len(password) < 12 or password != confirmation:
            QMessageBox.warning(self, "رمز معتبر نیست", "رمزها باید یکسان و حداقل ۱۲ نویسه باشند.")
            return
        path, _ = PersianFileDialog.getSaveFileName(self, "ذخیره بک‌آپ قابل انتقال کلید", "samin-publisher-key-encrypted.pem",
            "بک‌آپ رمزگذاری‌شده کلید (*.pem)", options=PersianFileDialog.Option.DontConfirmOverwrite)
        if not path:
            return
        if not path.lower().endswith(".pem"):
            path += ".pem"
        try:
            saved = self.issuer.export_encrypted(path, password)
            self.status.setText(f"بک‌آپ قابل انتقال کلید ساخته شد:\n{saved}\nآن را خارج از این رایانه نگه دارید و رمز را جداگانه حفظ کنید.")
        except PublisherError as error:
            QMessageBox.warning(self, "بک‌آپ کلید تهیه نشد", str(error))

    def unlock_key_backup(self):
        path, _ = PersianFileDialog.getOpenFileName(self, "انتخاب بک‌آپ کلید ناشر", "", "بک‌آپ رمزگذاری‌شده کلید (*.pem)")
        if not path:
            return
        password, accepted = QInputDialog.getText(self, "باز کردن بک‌آپ کلید", "رمز بک‌آپ کلید را وارد کنید:", QLineEdit.EchoMode.Password)
        if not accepted:
            return
        try:
            candidate = self.issuer.unlock_backup(path, password)
        except PublisherError as error:
            QMessageBox.warning(self, "بک‌آپ کلید پذیرفته نشد", str(error))
            return
        self.issuer = candidate
        self.refresh_key()
        self.status.setText("کلید قبلی سمین افزار برای این نشست باز شد. اکنون می‌توانید مجوزهای سازگار با مشتریان فعلی صادر کنید. "
                            "با بستن ابزار، برای استفاده بعدی فایل بک‌آپ و رمز را دوباره وارد کنید.")

    def choose_key(self):
        path, _ = PersianFileDialog.getOpenFileName(self, "انتخاب کلید محافظت‌شده ناشر", str(self.issuer.key_path.parent), "کلید ناشر (*.dpapi)")
        if not path:
            return
        candidate = LicenseIssuer(path, self.issuer.public_keys, self.issuer.clock)
        try:
            candidate.check_key()
        except PublisherError as error:
            QMessageBox.warning(self, "کلید پذیرفته نشد", str(error))
            return
        self.issuer = candidate
        self.refresh_key()

    def generate(self):
        try:
            device = normalize_device(self.device.text())
            customer = self.customer.text().strip()
            expires = self.expiry()
            self.issuer.validate_fields(device, customer, expires)
            self.issuer.check_key()
            self.device.setText(device)
            self.output_directory.mkdir(parents=True, exist_ok=True)
            name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", customer).strip(" .")[:70] or "customer"
            filename = f"{name}_{jdatetime.datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}.amval-license"
            path, _ = PersianFileDialog.getSaveFileName(self, "ذخیره مجوز مشتری", str(self.output_directory / filename),
                "فایل مجوز (*.amval-license)", options=PersianFileDialog.Option.DontConfirmOverwrite)
            if not path:
                return
            if not path.lower().endswith(".amval-license"):
                path += ".amval-license"
            self.last_saved = self.issuer.issue(device, customer, path, expires)
            self.folder_button.setEnabled(True)
            period = "دائمی" if expires is None else fa_text(jdatetime.date(self.year.value(), self.month.value(), self.day.value()).strftime("%Y/%m/%d"))
            self.status.setText(f"مجوز {customer} با اعتبار {period} ساخته شد.\nفایل را برای مشتری ارسال کنید:\n{self.last_saved}")
        except (PublisherError, ValueError, OSError) as error:
            self.status.setText(str(error))
            QMessageBox.warning(self, "مجوز ساخته نشد", str(error))

    def open_output(self):
        if self.last_saved:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.last_saved.parent)))
