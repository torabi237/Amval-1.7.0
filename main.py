"""نقطه ورود برنامه محاسبه استهلاک دارایی‌های ثابت."""
import sys

from PyQt6.QtWidgets import QApplication, QDialog, QMessageBox
from PyQt6.QtCore import QLockFile
from PyQt6.QtGui import QIcon
from core.paths import data_directory, resource_path
from core.product import PUBLISHER, VERSION
from services.license_service import LicenseError, LicenseService
from ui.license_dialog import LicenseDialog
from core.windows_runtime import ApplicationMarker

from database.db_manager import DatabaseManager
from ui.theme import apply_theme
from services.auth_service import AuthService
from ui.session_controller import SessionController
from services.backup_service import BackupService


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("Amval")
    app.setApplicationVersion(VERSION)
    app.setOrganizationName(PUBLISHER)
    app.setWindowIcon(QIcon(str(resource_path("assets/amval.ico"))))
    apply_theme(app)
    if len(sys.argv) == 3 and sys.argv[1] == "--check-installation":
        from core.install_check import check_installation
        return check_installation(sys.argv[2])
    application_marker = ApplicationMarker()
    license_service = LicenseService()
    if license_service.required:
        try:
            license_service.require_valid()
        except LicenseError:
            dialog = LicenseDialog(license_service, mandatory=True)
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return 0
    directory = data_directory()
    directory.mkdir(parents=True, exist_ok=True)
    application_lock = QLockFile(str(directory / "application.lock"))
    application_lock.setStaleLockTime(0)
    if not application_lock.tryLock(0):
        QMessageBox.information(None, "برنامه در حال اجراست", "یک نسخه از برنامه با همین بانک باز است. ابتدا آن را ببندید.")
        return 0
    app.setQuitOnLastWindowClosed(False)
    try:
        db = DatabaseManager()
    except Exception as error:
        application_lock.unlock()
        QMessageBox.critical(None, "باز کردن بانک ممکن نشد", str(error))
        return 1
    controller = None
    try:
        auth = AuthService(db)
        backup = BackupService(db, auth)
        controller = SessionController(app, db, auth, backup, license_service)
        app.aboutToQuit.connect(controller.prepare_exit)
        if not controller.open_login():
            return 0
        return app.exec()
    finally:
        try:
            if controller is not None:
                controller.prepare_exit()
        finally:
            db.close()
            application_lock.unlock()
            application_marker.close()


if __name__ == "__main__":
    sys.exit(main())
