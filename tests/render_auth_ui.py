"""تصویر فرم‌های ورود با بانک و حساب‌های نمونه مستقل."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PyQt6.QtWidgets import QApplication
from database.db_manager import DatabaseManager
from services.auth_service import AuthService
from ui.auth_dialogs import ChangePasswordDialog, CreateUserDialog, LoginDialog, UsersDialog
from ui.theme import apply_theme


def main():
    root = Path(__file__).resolve().parent.parent
    app = QApplication([])
    apply_theme(app)
    db = DatabaseManager(":memory:")
    auth = AuthService(db)
    login = LoginDialog(auth)
    login.show()
    app.processEvents()
    login.grab().save(str(root / "login_preview.png"))
    login.close()
    auth.authenticate("admin", "123456")
    change = ChangePasswordDialog(auth, mandatory=True)
    change.show()
    app.processEvents()
    change.grab().save(str(root / "tests" / "_password_preview.png"))
    change.close()
    auth.change_password("123456", "Demo-admin-password-2026")
    auth.create_user("accountant", "کارشناس حسابداری", "Demo-temporary-password-2026")
    for dialog, name in ((CreateUserDialog(auth), "_create_user_preview.png"), (UsersDialog(auth), "_users_preview.png")):
        dialog.show()
        app.processEvents()
        dialog.grab().save(str(root / "tests" / name))
        dialog.close()
    db.close()


if __name__ == "__main__":
    main()
