"""بررسی ورود، تغییر رمز اجباری، مجوز مدیر و چرخه خروج؛ بدون بانک واقعی."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PyQt6.QtWidgets import QApplication, QDialog

from core.depreciation import Asset
from core.security import hash_password, verify_password
from database.db_manager import DatabaseManager
from services.auth_service import AuthError, AuthService
from services.organization import Organization
from ui.auth_dialogs import ChangePasswordDialog, CreateUserDialog, LoginDialog, UsersDialog
from ui.main_window import MainWindow
from ui.session_controller import SessionController
from ui.theme import apply_theme

ADMIN_PASSWORD = "Changed-admin-2026"
TEMP_PASSWORD = "Temporary-user-2026"
USER_PASSWORD = "Changed-user-2026"


class AuthTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        apply_theme(cls.app)

    def setUp(self):
        self.db = DatabaseManager(":memory:")
        self.now = [1000.0]
        self.auth = AuthService(self.db, lambda: self.now[0])

    def tearDown(self):
        self.db.close()

    def login_admin(self):
        self.auth.authenticate("admin", "123456")
        return self.auth.change_password("123456", ADMIN_PASSWORD)

    def test_password_hash_salt_and_exact_input(self):
        hashed = hash_password("Pass۱۲۳۴56")
        self.assertNotIn("Pass", hashed)
        self.assertNotEqual(hashed, hash_password("Pass۱۲۳۴56"))
        self.assertTrue(verify_password("Pass۱۲۳۴56", hashed))
        self.assertFalse(verify_password("Pass123456", hashed))
        self.assertFalse(verify_password("pass۱۲۳۴56", hashed))
        self.assertFalse(verify_password("x", "broken"))
        self.assertFalse(verify_password("x", "pbkdf2_sha256$600000$?$?"))

    def test_default_login_requires_change_and_never_grants_pending_admin_access(self):
        user = self.auth.authenticate("ADMIN", "123456")
        self.assertTrue(user.must_change_password)
        self.assertIsNone(self.auth.current_user)
        self.assertTrue(self.auth.needs_initial_setup)
        with self.assertRaises(AuthError):
            self.auth.list_users()
        with self.assertRaises(AuthError):
            self.auth.create_user("newuser", "", TEMP_PASSWORD, "admin")
        with self.assertRaises(AuthError):
            MainWindow(self.db, self.auth)
        with self.assertRaises(AuthError):
            self.auth.change_password("123456", "short")
        self.auth.change_password("123456", ADMIN_PASSWORD)
        self.assertTrue(self.auth.current_user.is_admin)
        self.assertFalse(self.auth.needs_initial_setup)
        with self.assertRaises(AuthError):
            self.auth.change_password(ADMIN_PASSWORD, ADMIN_PASSWORD)
        with self.assertRaises(AuthError):
            self.auth.authenticate("admin", "123456")

    def test_restarting_preserves_credentials_assets_and_organization(self):
        with tempfile.TemporaryDirectory() as temp:
            db = DatabaseManager(Path(temp) / "assets.db")
            db.add_asset(Asset("001", "رایانه", "1402/01/01", "1402/01/01", 120000, useful_life=5))
            db.save_organization(Organization(name="سازمان تست"))
            auth = AuthService(db)
            auth.authenticate("admin", "123456")
            auth.change_password("123456", ADMIN_PASSWORD)
            stored = db.conn.execute("SELECT password_hash FROM users WHERE username = 'admin'").fetchone()[0]
            db.close()
            db = DatabaseManager(Path(temp) / "assets.db")
            auth = AuthService(db)
            self.assertFalse(auth.needs_initial_setup)
            self.assertIsNone(auth.current_user)
            self.assertEqual(db.conn.execute("SELECT password_hash FROM users").fetchone()[0], stored)
            self.assertFalse(verify_password("123456", stored))
            self.assertEqual(auth.authenticate("admin", ADMIN_PASSWORD).username, "admin")
            self.assertEqual(db.get_asset("001").cost, 120000)
            self.assertEqual(db.get_organization().name, "سازمان تست")
            db.close()

    def test_lockout_persists_across_service_restart_and_expires(self):
        for _ in range(5):
            with self.assertRaises(AuthError):
                self.auth.authenticate("admin", "wrong")
        restarted = AuthService(self.db, lambda: self.now[0])
        with self.assertRaises(AuthError):
            restarted.authenticate("admin", "123456")
        self.now[0] += 301
        self.assertTrue(restarted.authenticate("admin", "123456").must_change_password)
        row = self.db.conn.execute("SELECT failed_attempts, locked_until FROM users").fetchone()
        self.assertEqual(tuple(row), (0, 0))
        with self.assertRaises(AuthError):
            restarted.authenticate("admin' OR 1=1 --", "123456")

    def test_user_permissions_disabled_accounts_and_admin_reset(self):
        admin = self.login_admin()
        user = self.auth.create_user("Account01", "کاربر نمونه", TEMP_PASSWORD)
        self.assertEqual(user.username, "account01")
        with self.assertRaises(AuthError):
            self.auth.create_user("ACCOUNT01", "", TEMP_PASSWORD)
        other = AuthService(self.db, lambda: self.now[0])
        self.assertTrue(other.authenticate("account01", TEMP_PASSWORD).must_change_password)
        self.assertIsNone(other.current_user)
        other.change_password(TEMP_PASSWORD, USER_PASSWORD)
        with self.assertRaises(AuthError):
            other.list_users()
        with self.assertRaises(AuthError):
            other.create_user("hacker", "", TEMP_PASSWORD, "admin")
        with self.assertRaises(AuthError):
            other.set_active(admin.id, False)
        self.auth.set_active(user.id, False)
        self.assertIsNone(other.current_user)
        with self.assertRaises(AuthError):
            other.authenticate(user.username, USER_PASSWORD)
        self.auth.set_active(user.id, True)
        other.authenticate(user.username, USER_PASSWORD)
        self.auth.reset_password(user.id, "Reset-temporary-2026")
        self.assertIsNone(other.current_user)
        with self.assertRaises(AuthError):
            other.authenticate(user.username, USER_PASSWORD)
        self.assertTrue(other.authenticate(user.username, "Reset-temporary-2026").must_change_password)
        with self.assertRaises(AuthError):
            self.auth.set_active(admin.id, False)
        with self.assertRaises(AuthError):
            self.auth.reset_password(admin.id, TEMP_PASSWORD)

    def test_bootstrap_does_not_recreate_deleted_account(self):
        with self.db.conn:
            self.db.conn.execute("DELETE FROM users")
        restarted = AuthService(self.db)
        self.assertEqual(self.db.conn.execute("SELECT COUNT(*) FROM users").fetchone()[0], 0)
        with self.assertRaises(AuthError):
            restarted.authenticate("admin", "123456")

    def test_login_dialog_mandatory_change_cancel_and_success(self):
        dialog = LoginDialog(self.auth)
        dialog.password.setText("wrong")
        dialog.accept()
        self.assertNotEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.assertIsNone(self.auth.current_user)
        dialog.password.setText("123456")
        with patch.object(ChangePasswordDialog, "exec", return_value=QDialog.DialogCode.Rejected):
            dialog.accept()
        self.assertIsNone(self.auth.current_user)
        self.assertNotEqual(dialog.result(), QDialog.DialogCode.Accepted)
        def complete_change(change):
            change.new_password.setText(ADMIN_PASSWORD)
            change.confirm_password.setText(ADMIN_PASSWORD)
            change.accept()
            return change.result()
        dialog.password.setText("123456")
        with patch.object(ChangePasswordDialog, "exec", complete_change):
            dialog.accept()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.assertTrue(dialog.user.is_admin)
        self.assertEqual(dialog.password.text(), "")
        dialog.close()

    def test_creation_form_and_non_admin_menu(self):
        self.login_admin()
        form = CreateUserDialog(self.auth)
        form.username.setText("sample-user")
        form.full_name.setText("کاربر نمونه")
        form.password.setText(TEMP_PASSWORD)
        form.confirm_password.setText("mismatch")
        form.accept()
        self.assertNotEqual(form.result(), QDialog.DialogCode.Accepted)
        form.confirm_password.setText(TEMP_PASSWORD)
        form.accept()
        self.assertEqual(form.result(), QDialog.DialogCode.Accepted)
        form.close()
        manager = UsersDialog(self.auth)
        self.assertEqual(manager.table.rowCount(), 2)
        self.assertNotIn("password_hash", manager.table.horizontalHeaderItem(0).text())
        manager.close()
        self.auth.authenticate("sample-user", TEMP_PASSWORD)
        self.auth.change_password(TEMP_PASSWORD, USER_PASSWORD)
        window = MainWindow(self.db, self.auth)
        window.wait_for_data()
        labels = [action.text() for action in window.account_menu.actions()]
        self.assertNotIn("مدیریت کاربران", labels)
        self.assertIn("تغییر رمز عبور", labels)
        window.close()

    def test_controller_logout_closes_data_window_and_clears_session(self):
        self.login_admin()
        controller = SessionController(self.app, self.db, self.auth)
        controller.window = MainWindow(self.db, self.auth)
        controller.window.wait_for_data()
        controller.window.closed.connect(controller.window_closed)
        controller.window.show()
        with patch("ui.session_controller.QTimer.singleShot") as timer, patch.object(self.app, "quit") as quit_app:
            controller.logout()
            self.assertIsNone(controller.window)
            self.assertIsNone(self.auth.current_user)
            timer.assert_called_once()
            quit_app.assert_not_called()
        controller.deleteLater()

    def test_controller_relogin_and_cancel_do_not_reuse_old_session(self):
        self.login_admin()
        controller = SessionController(self.app, self.db, self.auth)
        def complete_login(dialog):
            dialog.password.setText(ADMIN_PASSWORD)
            dialog.accept()
            return dialog.result()
        with patch.object(LoginDialog, "exec", complete_login):
            self.assertTrue(controller.open_login())
        first_window = controller.window
        with patch("ui.session_controller.QTimer.singleShot"), patch.object(self.app, "quit"):
            controller.logout()
        self.assertFalse(first_window.isVisible())
        self.assertIsNone(self.auth.current_user)
        with patch.object(LoginDialog, "exec", complete_login):
            self.assertTrue(controller.open_login())
        self.assertIsNot(controller.window, first_window)
        with patch.object(self.app, "quit") as quit_app:
            controller.window.close()
            quit_app.assert_called_once()
        self.assertIsNone(self.auth.current_user)
        with patch.object(LoginDialog, "exec", return_value=QDialog.DialogCode.Accepted), patch.object(self.app, "quit"):
            self.assertFalse(controller.open_login())
        self.assertIsNone(self.auth.current_user)
        controller.deleteLater()

    def test_cancelled_password_forms_clear_secret_fields(self):
        self.login_admin()
        form = CreateUserDialog(self.auth)
        form.password.setText(TEMP_PASSWORD)
        form.confirm_password.setText(TEMP_PASSWORD)
        form.reject()
        self.assertEqual(form.password.text(), "")
        self.assertEqual(form.confirm_password.text(), "")
        change = ChangePasswordDialog(self.auth)
        change.current_password.setText(ADMIN_PASSWORD)
        change.new_password.setText(USER_PASSWORD)
        change.reject()
        self.assertEqual(change.current_password.text(), "")
        self.assertEqual(change.new_password.text(), "")


if __name__ == "__main__":
    unittest.main()
