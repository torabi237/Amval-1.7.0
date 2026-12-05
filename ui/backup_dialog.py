"""بک‌آپ دستی، انتخاب پوشه خودکار و مشاهده نسخه‌های خودکار اخیر."""
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QAbstractItemView, QApplication, QDialog, QFrame, QHBoxLayout, QLabel, QMessageBox,
    QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from core.presentation import fa_number, fa_text
from services.backup_service import BackupError
from services.restore_service import RestoreService
from ui.widgets import PersianFileDialog as QFileDialog
from ui.widgets import action_button, page_header


class BackupDialog(QDialog):
    def __init__(self, service, parent=None):
        super().__init__(parent)
        service._require_admin()
        self.service = service
        self.restore_result = None
        self.setWindowTitle("پشتیبان‌گیری و بازیابی دیتابیس")
        self.resize(1020, 720)
        self.setMinimumSize(760, 570)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(16)
        header, _ = page_header(
            "پشتیبان‌گیری و بازیابی اطلاعات",
            "نسخه کامل دارایی‌ها، مشخصات سازمان و کاربران؛ بک‌آپ خودکار در هر خروج عادی از برنامه تهیه می‌شود. "
            "از نسخه‌های خودکار، ۳۰ نسخه اخیر نگهداری و نسخه‌های قدیمی‌تر پاک می‌شوند؛ بک‌آپ دستی و ایمنی حذف نمی‌شوند.",
            "export")
        layout.addWidget(header)
        card = QFrame()
        card.setObjectName("Card")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(18, 18, 18, 18)
        card_layout.setSpacing(12)
        label = QLabel("پوشه ذخیره بک‌آپ خودکار")
        label.setObjectName("SectionTitle")
        card_layout.addWidget(label)
        self.directory = QLabel()
        self.directory.setTextFormat(Qt.TextFormat.PlainText)
        self.directory.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.directory.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.directory.setWordWrap(True)
        card_layout.addWidget(self.directory)
        buttons = QHBoxLayout()
        self.manual_button = action_button("تهیه بک‌آپ دستی", self.manual_backup, "export", "primary")
        self.folder_button = action_button("انتخاب پوشه خودکار", self.choose_directory)
        self.restore_button = action_button("بازیابی فایل بک‌آپ", self.restore_file, "import")
        buttons.addWidget(self.manual_button)
        buttons.addWidget(self.folder_button)
        buttons.addWidget(self.restore_button)
        buttons.addStretch()
        card_layout.addLayout(buttons)
        layout.addWidget(card)
        heading = QLabel("بک‌آپ‌های خودکار اخیر")
        heading.setObjectName("SectionTitle")
        layout.addWidget(heading)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["نام فایل", "زمان ذخیره (شمسی)", "حجم"])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(46)
        self.table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self.table, 1)
        self.status = QLabel()
        self.status.setObjectName("Muted")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        footer = QFrame()
        footer.setObjectName("DialogFooter")
        bottom = QHBoxLayout(footer)
        bottom.setContentsMargins(12, 10, 12, 10)
        bottom.addWidget(action_button("بازیابی نسخه انتخاب‌شده", self.restore_selected))
        bottom.addStretch()
        bottom.addWidget(action_button("بستن", self.reject))
        layout.addWidget(footer)
        self.refresh()

    def refresh(self):
        self.directory.setText(str(self.service.auto_directory))
        try:
            files = self.service.recent_auto_backups()
        except (BackupError, OSError) as error:
            self.status.setText(str(error))
            return
        self.table.setRowCount(len(files))
        for row, backup in enumerate(files):
            for column, text in enumerate((backup.path.name, fa_text(backup.created_at),
                                           fa_number(backup.size / 1024 / 1024, decimals=2) + " مگابایت")):
                item = QTableWidgetItem(text)
                item.setToolTip(str(backup.path))
                item.setData(Qt.ItemDataRole.UserRole, str(backup.path))
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(row, column, item)
        self.table.resizeColumnsToContents()
        self.status.setText(f"{fa_number(len(files))} نسخه اخیر" if files else
                            "پس از اولین خروج از برنامه، نسخه خودکار در این فهرست نمایش داده می‌شود.")

    def choose_directory(self):
        directory = QFileDialog.getExistingDirectory(self, "انتخاب پوشه بک‌آپ خودکار", str(self.service.auto_directory))
        if not directory:
            return
        try:
            self.service.set_auto_directory(directory)
            self.refresh()
        except (BackupError, OSError) as error:
            QMessageBox.warning(self, "پوشه بک‌آپ", str(error))

    def manual_backup(self):
        path, _ = QFileDialog.getSaveFileName(self, "ذخیره نسخه پشتیبان",
            str(self.service.auto_directory / self.service.filename()), "بانک اطلاعاتی (*.db *.sqlite *.sqlite3)")
        if not path:
            return
        if not Path(path).suffix:
            path += ".db"
            if Path(path).exists() and QMessageBox.question(self, "جایگزینی فایل", "فایل موجود جایگزین شود؟") != QMessageBox.StandardButton.Yes:
                return
        self.manual_button.setEnabled(False)
        self.folder_button.setEnabled(False)
        self.status.setText("در حال تهیه و بررسی سلامت نسخه پشتیبان…")
        self.status.repaint()
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            saved = self.service.create_manual_backup(path)
            self.refresh()
            self.status.setText(f"نسخه پشتیبان ذخیره شد:\n{saved}")
        except BackupError as error:
            self.status.setText(str(error))
            QMessageBox.warning(self, "خطا در پشتیبان‌گیری", str(error))
        finally:
            QApplication.restoreOverrideCursor()
            self.manual_button.setEnabled(True)
            self.folder_button.setEnabled(True)

    def restore_selected(self):
        row = self.table.currentRow()
        if row < 0:
            QMessageBox.information(self, "بازیابی", "یک نسخه از فهرست انتخاب کنید.")
            return
        self.restore_path(self.table.item(row, 0).data(Qt.ItemDataRole.UserRole))

    def restore_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "انتخاب بک‌آپ برای بازیابی", str(self.service.auto_directory),
                                             "بانک اطلاعاتی (*.db *.sqlite *.sqlite3)")
        if path:
            self.restore_path(path)

    def restore_path(self, path):
        restore = RestoreService(self.service)
        try:
            info = restore.inspect(path)
            text = (f"فایل: {info.path.name}\nسازمان: {info.organization or 'ثبت نشده'}\n"
                    f"تعداد دارایی: {fa_number(info.asset_count)}\nتعداد کاربر: {fa_number(info.user_count)}\n\n"
                    "تمام اطلاعات و حساب‌های فعلی با این نسخه جایگزین می‌شوند. ابتدا از وضعیت فعلی بک‌آپ ایمنی تهیه می‌شود. "
                    "پس از بازیابی باید با حساب و رمز موجود در بک‌آپ دوباره وارد شوید. مجوز دستگاه تغییر نمی‌کند.\n\nبازیابی انجام شود؟")
            if QMessageBox.question(self, "تأیید بازیابی", text,
                                   QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                   QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                self.restore_result = restore.restore(path)
            finally:
                QApplication.restoreOverrideCursor()
            self.accept()
        except BackupError as error:
            QMessageBox.warning(self, "بازیابی انجام نشد", str(error))
