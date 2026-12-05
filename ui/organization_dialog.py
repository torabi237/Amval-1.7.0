"""فرم مشخصات سازمان استفاده‌کننده."""
import re

from PyQt6.QtCore import QByteArray, QBuffer, QIODevice, Qt
from PyQt6.QtGui import QImage, QPixmap
from PyQt6.QtWidgets import (
    QDialog, QDialogButtonBox, QFormLayout, QFrame, QHBoxLayout,
    QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea, QTextEdit, QVBoxLayout, QWidget,
)

from services.organization import FIELDS, Organization
from core.presentation import canonical_text, fa_text
from ui.widgets import PersianFileDialog as QFileDialog
from ui.widgets import PersianLineEdit, page_header


class OrganizationDialog(QDialog):
    def __init__(self, db, parent=None):
        super().__init__(parent)
        self.db = db
        self.organization = db.get_organization()
        self.logo = self.organization.logo
        self.setWindowTitle("مشخصات سازمان استفاده‌کننده")
        self.resize(720, 840)
        self.fields = {}
        content = QWidget()
        content.setObjectName("Card")
        form = QFormLayout(content)
        form.setContentsMargins(22, 20, 22, 20)
        form.setSpacing(12)
        for key, label in FIELDS:
            edit = QTextEdit() if key in ("address", "report_note") else QLineEdit() if key in ("email", "website") else PersianLineEdit()
            if isinstance(edit, QTextEdit):
                edit.setMaximumHeight(85)
                edit.setPlainText(fa_text(getattr(self.organization, key)))
            else:
                edit.setText(getattr(self.organization, key))
                if key in ("email", "website"):
                    edit.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
            self.fields[key] = edit
            form.addRow(label + (" *:" if key == "name" else ":"), edit)
        self.logo_preview = QLabel()
        self.logo_preview.setFixedSize(110, 110)
        self.logo_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.logo_preview.setObjectName("Avatar")
        choose = QPushButton("انتخاب لوگو")
        choose.clicked.connect(self.choose_logo)
        remove = QPushButton("حذف لوگو")
        remove.clicked.connect(self.remove_logo)
        logo_bar = QHBoxLayout()
        logo_bar.addWidget(choose)
        logo_bar.addWidget(remove)
        form.addRow("لوگو:", self.logo_preview)
        form.addRow(logo_bar)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(content)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("ذخیره")
        buttons.button(QDialogButtonBox.StandardButton.Save).setProperty("role", "primary")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("انصراف")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(14)
        header, _ = page_header("هویت سازمان", "مشخصات و لوگوی سازمان برای سربرگ گزارش‌ها", "org")
        layout.addWidget(header)
        layout.addWidget(scroll)
        footer = QFrame()
        footer.setObjectName("DialogFooter")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(12, 10, 12, 10)
        footer_layout.addStretch()
        footer_layout.addWidget(buttons)
        layout.addWidget(footer)
        self.update_logo()

    def update_logo(self):
        self.logo_preview.clear()
        if self.logo:
            pixmap = QPixmap()
            pixmap.loadFromData(self.logo)
            self.logo_preview.setPixmap(pixmap.scaled(100, 100, Qt.AspectRatioMode.KeepAspectRatio,
                                                     Qt.TransformationMode.SmoothTransformation))
        else:
            self.logo_preview.setText("لوگویی انتخاب نشده است")

    def choose_logo(self):
        path, _ = QFileDialog.getOpenFileName(self, "انتخاب لوگو", "", "تصویر (*.png *.jpg *.jpeg *.bmp)")
        if not path:
            return
        image = QImage(path)
        if image.isNull():
            QMessageBox.warning(self, "لوگو", "تصویر قابل خواندن نیست.")
            return
        # خروجی PNG با بوم مربع برای حفظ نسبت تصویر در هر دو قالب گزارش.
        image = image.scaled(240, 240, Qt.AspectRatioMode.KeepAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
        from PyQt6.QtGui import QPainter
        canvas = QImage(240, 240, QImage.Format.Format_ARGB32)
        canvas.fill(Qt.GlobalColor.transparent)
        painter = QPainter(canvas)
        painter.drawImage((240 - image.width()) // 2, (240 - image.height()) // 2, image)
        painter.end()
        data = QByteArray()
        buffer = QBuffer(data)
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        if not canvas.save(buffer, "PNG"):
            QMessageBox.warning(self, "لوگو", "ذخیره تصویر ممکن نشد.")
            return
        self.logo = bytes(data)
        self.update_logo()

    def remove_logo(self):
        self.logo = b""
        self.update_logo()

    def accept(self):
        values = {key: (edit.toPlainText() if isinstance(edit, QTextEdit) else edit.text()).strip()
                  for key, edit in self.fields.items()}
        values = {key: value if key in ("email", "website") else canonical_text(value)
                  for key, value in values.items()}
        if not values["name"]:
            QMessageBox.warning(self, "مشخصات سازمان", "نام سازمان را وارد کنید.")
            self.fields["name"].setFocus()
            return
        if values["email"] and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", values["email"]):
            QMessageBox.warning(self, "مشخصات سازمان", "آدرس ایمیل معتبر نیست.")
            return
        try:
            self.db.save_organization(Organization(**values, logo=self.logo))
        except Exception as error:
            QMessageBox.critical(self, "خطا در ذخیره مشخصات", fa_text(error))
            return
        super().accept()
