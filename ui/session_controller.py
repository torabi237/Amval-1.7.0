"""چرخه ورود، باز کردن برنامه و خروج از حساب بدون نگهداری رمز."""
from PyQt6.QtCore import QObject, QTimer
from PyQt6.QtWidgets import QDialog, QMessageBox

from ui.auth_dialogs import LoginDialog
from ui.main_window import MainWindow
from ui.widgets import fit_to_screen
from services.backup_service import BackupError
from services.license_service import LicenseError
from services.update_service import UpdateError, UpdateService
from ui.license_dialog import LicenseDialog


class SessionController(QObject):
    def __init__(self, app, db, auth, backup_service=None, license_service=None):
        super().__init__(app)
        self.app = app
        self.db = db
        self.auth = auth
        self.backup_service = backup_service
        self.license_service = license_service
        self._backup_handled = False
        self._backup_in_progress = False
        self.last_auto_backup_path = None
        self.window = None
        self._returning_to_login = False

    def open_login(self):
        self.auth.logout()
        if self.license_service and self.license_service.required:
            try:
                self.license_service.require_valid()
            except LicenseError:
                license_dialog = LicenseDialog(self.license_service, mandatory=True)
                fit_to_screen(license_dialog)
                if license_dialog.exec() != QDialog.DialogCode.Accepted:
                    self.prepare_exit()
                    self.app.quit()
                    return False
        dialog = LoginDialog(self.auth)
        fit_to_screen(dialog)
        if dialog.exec() != QDialog.DialogCode.Accepted or self.auth.current_user is None:
            self.prepare_exit()
            self.auth.logout()
            self.app.quit()
            return False
        self.window = MainWindow(self.db, self.auth, self.backup_service, self.license_service)
        self.window.logoutRequested.connect(self.logout)
        self.window.closed.connect(self.window_closed)
        self.window.databaseRestored.connect(self.database_restored)
        self.window.updateRequested.connect(self.install_update)
        fit_to_screen(self.window)
        self.window.show()
        return True

    def window_closed(self):
        if not self._returning_to_login:
            self.prepare_exit()
            self.auth.logout()
            self.app.quit()

    def prepare_exit(self):
        if self._backup_handled or self._backup_in_progress or not self.backup_service:
            return
        self._backup_in_progress = True
        try:
            while True:
                try:
                    self.last_auto_backup_path = self.backup_service.create_auto_backup()
                    self._backup_handled = True
                    return
                except (BackupError, OSError) as error:
                    notice = QMessageBox(QMessageBox.Icon.Warning, "بک‌آپ خودکار ناموفق",
                        "نسخه پشتیبان خودکار تهیه نشد. می‌توانید دوباره تلاش کنید یا بدون بک‌آپ خارج شوید.")
                    notice.setDetailedText(str(error))
                    retry = notice.addButton("تلاش مجدد", QMessageBox.ButtonRole.AcceptRole)
                    notice.addButton("خروج بدون بک‌آپ", QMessageBox.ButtonRole.RejectRole)
                    notice.exec()
                    if notice.clickedButton() is not retry:
                        self._backup_handled = True
                        return
        finally:
            self._backup_in_progress = False

    def logout(self):
        if self._returning_to_login:
            return
        self._returning_to_login = True
        self.auth.logout()
        if self.window:
            self.window.close()
            self.window.deleteLater()
            self.window = None
        self._returning_to_login = False
        QTimer.singleShot(0, self.open_login)

    def database_restored(self, result):
        # Stop the old session before any window can read restored accounts.
        self._returning_to_login = True
        self.auth.logout()
        if self.window:
            self.window.close()
            self.window.deleteLater()
            self.window = None
        self._returning_to_login = False
        self._backup_handled = False
        QMessageBox.information(None, "بازیابی کامل شد",
            f"اطلاعات بازیابی شد. با حساب موجود در بک‌آپ دوباره وارد شوید.\nبک‌آپ ایمنی وضعیت قبلی:\n{result.safety_backup}")
        QTimer.singleShot(0, self.open_login)

    def install_update(self, prepared):
        try:
            if not self.auth.current_user or not self.auth.current_user.is_admin:
                raise UpdateError("نصب به‌روزرسانی فقط برای مدیر سیستم مجاز است.")
            if self.license_service:
                self.license_service.require_valid()
            safety = self.backup_service.create_manual_backup(
                self.backup_service.auto_directory / self.backup_service.filename("before_update"))
            self.db.log_event("update", self.auth.current_user.username, f"{prepared.version}; {safety}")
            UpdateService().schedule(prepared)
            self._backup_handled = True
            if self.window:
                self.window.close()
            else:
                self.app.quit()
        except (BackupError, UpdateError, LicenseError, OSError) as error:
            QMessageBox.warning(self.window, "به‌روزرسانی شروع نشد", str(error))
