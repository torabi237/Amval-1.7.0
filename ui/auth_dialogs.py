"""ورود، تغییر رمز و مدیریت کاربران با ظاهر و قلم یکپارچه برنامه."""
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QFormLayout, QFrame,
    QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout,
)

from core.presentation import fa_number, fa_text
from services.auth_service import AuthError
from ui.widgets import PersianLineEdit, action_button, fit_to_screen, page_header, section_card


def credential_field(password=False):
    # شناسه و رمز نباید مانند اعداد مالی تبدیل یا نرمال‌سازی شوند.
    field = QLineEdit()
    field.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
    field.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignAbsolute)
    field.setMaxLength(128 if password else 64)
    if password:
        field.setEchoMode(QLineEdit.EchoMode.Password)
        field.setProperty("credentialSecret", True)
        field.setInputMethodHints(Qt.InputMethodHint.ImhSensitiveData | Qt.InputMethodHint.ImhNoPredictiveText
                                  | Qt.InputMethodHint.ImhNoAutoUppercase)
    return field


def show_passwords(layout, *fields):
    checkbox = QCheckBox("نمایش رمز عبور")
    checkbox.toggled.connect(lambda show: [field.setEchoMode(
        QLineEdit.EchoMode.Normal if show else QLineEdit.EchoMode.Password) for field in fields])
    layout.addWidget(checkbox)
    return checkbox


class CredentialDialog(QDialog):
    def __init__(self, title, description, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(510)
        self.layout_box = QVBoxLayout(self)
        self.layout_box.setContentsMargins(28, 26, 28, 24)
        self.layout_box.setSpacing(14)
        header, self.heading = page_header(title, description, "logo")
        self.layout_box.addWidget(header)
        card = QFrame()
        card.setObjectName("Card")
        self.card_layout = QVBoxLayout(card)
        self.card_layout.setContentsMargins(20, 20, 20, 20)
        self.card_layout.setSpacing(14)
        self.form = QFormLayout()
        self.form.setSpacing(14)
        self.card_layout.addLayout(self.form)
        self.layout_box.addWidget(card)
        self.error = QLabel()
        self.error.setObjectName("Error")
        self.error.setWordWrap(True)
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        self.layout_box.addWidget(self.error)
        self.bar = QHBoxLayout()
        self.layout_box.addLayout(self.bar)

    def buttons(self, accept_label, cancel_label="انصراف"):
        cancel = action_button(cancel_label, self.reject)
        accept = action_button(accept_label, self.accept, role="primary")
        accept.setDefault(True)
        self.bar.addStretch()
        self.bar.addWidget(cancel)
        self.bar.addWidget(accept)
        return accept

    def reject(self):
        for field in self.findChildren(QLineEdit):
            if field.property("credentialSecret"):
                field.clear()
        super().reject()


class ChangePasswordDialog(CredentialDialog):
    def __init__(self, auth, parent=None, mandatory=False, current_password=""):
        description = ("برای تکمیل اولین ورود، رمز موقت را تغییر دهید. تا زمان تغییر رمز، دسترسی به برنامه فعال نمی‌شود."
                       if mandatory else "رمز فعلی را وارد کنید و یک رمز جدید برای حساب خود انتخاب کنید.")
        super().__init__("تغییر رمز اولیه" if mandatory else "تغییر رمز عبور", description, parent)
        self.auth = auth
        self.current_password = credential_field(True)
        self.current_password.setText(current_password)
        self.new_password = credential_field(True)
        self.confirm_password = credential_field(True)
        self.form.addRow("رمز فعلی:", self.current_password)
        self.form.addRow("رمز جدید:", self.new_password)
        self.form.addRow("تکرار رمز جدید:", self.confirm_password)
        hint = QLabel("رمز جدید: ۸ تا ۱۲۸ نویسه؛ حروف بزرگ و کوچک و نوع ارقام در رمز تفاوت دارند.")
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        self.card_layout.addWidget(hint)
        show_passwords(self.card_layout, self.current_password, self.new_password, self.confirm_password)
        self.buttons("ذخیره و ادامه" if mandatory else "ذخیره رمز جدید")
        self.new_password.setFocus()

    def accept(self):
        if self.new_password.text() != self.confirm_password.text():
            self.error.setText("رمز جدید و تکرار آن یکسان نیستند.")
            return
        try:
            self.auth.change_password(self.current_password.text(), self.new_password.text())
        except AuthError as error:
            self.error.setText(str(error))
            return
        for field in (self.current_password, self.new_password, self.confirm_password):
            field.clear()
        super().accept()


class LoginDialog(CredentialDialog):
    def __init__(self, auth, parent=None):
        super().__init__("ورود به سامانه اموال", "برای دسترسی به دارایی‌ها و گزارش‌ها وارد حساب کاربری خود شوید.", parent)
        self.auth = auth
        self.user = None
        self.username = credential_field()
        self.username.setText("admin")
        self.password = credential_field(True)
        self.form.addRow("نام کاربری:", self.username)
        self.form.addRow("رمز عبور:", self.password)
        show_passwords(self.card_layout, self.password)
        self.error.setText("پس از پنج تلاش ناموفق، ورود حساب برای پنج دقیقه مسدود می‌شود.")
        self.error.setObjectName("Muted")
        if auth.needs_initial_setup:
            setup = QLabel('نام کاربری آغازین: <span style="font-family: Tahoma;">admin</span><br>'
                           'رمز آغازین: <span style="font-family: Tahoma;">123456</span><br>'
                           'در مرحله بعد، تغییر رمز اولیه الزامی است.')
            setup.setObjectName("SetupNotice")
            setup.setWordWrap(True)
            setup.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.card_layout.addWidget(setup)
        self.buttons("ورود به برنامه", "بستن برنامه")
        self.password.setFocus()

    def accept(self):
        try:
            user = self.auth.authenticate(self.username.text(), self.password.text())
        except AuthError as error:
            self.error.setObjectName("Error")
            self.error.style().unpolish(self.error)
            self.error.style().polish(self.error)
            self.error.setText(str(error))
            self.password.clear()
            self.password.setFocus()
            return
        if user.must_change_password:
            dialog = ChangePasswordDialog(self.auth, self, mandatory=True, current_password=self.password.text())
            self.password.clear()
            fit_to_screen(dialog)
            if dialog.exec() != QDialog.DialogCode.Accepted:
                self.auth.logout()
                self.error.setText("ورود تکمیل نشد؛ برای ورود به برنامه باید رمز موقت تغییر کند.")
                return
        self.password.clear()
        self.user = self.auth.current_user
        if self.user is not None:
            super().accept()

    def reject(self):
        self.auth.logout()
        self.password.clear()
        super().reject()


class CreateUserDialog(CredentialDialog):
    def __init__(self, auth, parent=None):
        super().__init__("ایجاد کاربر", "رمز موقت تعیین کنید؛ کاربر در نخستین ورود باید آن را تغییر دهد.", parent)
        self.auth = auth
        self.username = credential_field()
        self.username.setPlaceholderText("user.name")
        self.full_name = PersianLineEdit()
        self.password = credential_field(True)
        self.confirm_password = credential_field(True)
        self.role = QComboBox()
        self.role.addItem("کاربر", "user")
        self.role.addItem("مدیر سیستم", "admin")
        self.form.addRow("نام کاربری:", self.username)
        self.form.addRow("نام نمایشی:", self.full_name)
        self.form.addRow("سطح دسترسی:", self.role)
        self.form.addRow("رمز موقت:", self.password)
        self.form.addRow("تکرار رمز موقت:", self.confirm_password)
        hint = QLabel("نام کاربری لاتین است. رمز موقت حداقل ۸ نویسه دارد.")
        hint.setObjectName("Muted")
        self.card_layout.addWidget(hint)
        show_passwords(self.card_layout, self.password, self.confirm_password)
        self.buttons("ایجاد کاربر")

    def accept(self):
        if self.password.text() != self.confirm_password.text():
            self.error.setText("رمز موقت و تکرار آن یکسان نیستند.")
            return
        try:
            self.auth.create_user(self.username.text(), self.full_name.text(), self.password.text(), self.role.currentData())
        except AuthError as error:
            self.error.setText(str(error))
            return
        self.password.clear()
        self.confirm_password.clear()
        super().accept()


class ResetPasswordDialog(CredentialDialog):
    def __init__(self, auth, user, parent=None):
        super().__init__("بازنشانی رمز کاربر", f"یک رمز موقت جدید برای حساب {user.username} تعیین کنید.", parent)
        self.auth = auth
        self.user_id = user.id
        self.password = credential_field(True)
        self.confirm_password = credential_field(True)
        self.form.addRow("رمز موقت جدید:", self.password)
        self.form.addRow("تکرار رمز:", self.confirm_password)
        note = QLabel("رمز موقت حداقل ۸ نویسه دارد و در ورود بعدی باید تغییر کند.")
        note.setWordWrap(True)
        note.setObjectName("Muted")
        self.card_layout.addWidget(note)
        show_passwords(self.card_layout, self.password, self.confirm_password)
        self.buttons("ذخیره رمز موقت")

    def accept(self):
        if self.password.text() != self.confirm_password.text():
            self.error.setText("رمز موقت و تکرار آن یکسان نیستند.")
            return
        try:
            self.auth.reset_password(self.user_id, self.password.text())
        except AuthError as error:
            self.error.setText(str(error))
            return
        self.password.clear()
        self.confirm_password.clear()
        super().accept()


class UsersDialog(QDialog):
    def __init__(self, auth, parent=None):
        super().__init__(parent)
        self.auth = auth
        self.users = []
        self.setWindowTitle("مدیریت کاربران")
        self.resize(980, 680)
        self.setMinimumSize(760, 540)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(16)
        header, _ = page_header("مدیریت کاربران", "ایجاد حساب، فعال یا غیرفعال کردن کاربر و تعیین رمز موقت", "org")
        layout.addWidget(header)
        bar = QHBoxLayout()
        bar.addWidget(action_button("ایجاد کاربر", self.create_user, "plus", "primary"))
        self.toggle_button = action_button("تغییر وضعیت", self.toggle_user)
        self.reset_button = action_button("بازنشانی رمز", self.reset_password)
        bar.addWidget(self.toggle_button)
        bar.addWidget(self.reset_button)
        bar.addStretch()
        layout.addLayout(bar)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["نام کاربری", "نام نمایشی", "سطح دسترسی", "وضعیت", "رمز اولیه"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(48)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.itemSelectionChanged.connect(self.update_actions)
        card, card_layout = section_card("حساب‌های کاربری", name="org")
        card_layout.addWidget(self.table)
        layout.addWidget(card, 1)
        self.status = QLabel()
        self.status.setObjectName("Muted")
        layout.addWidget(self.status)
        close = action_button("بستن", self.reject)
        bottom = QHBoxLayout()
        bottom.addStretch()
        bottom.addWidget(close)
        layout.addLayout(bottom)
        self.refresh()

    def selected_user(self):
        selected = self.table.selectionModel().selectedRows()
        return self.users[selected[0].row()] if selected else None

    def update_actions(self):
        user = self.selected_user()
        actor = self.auth.current_user
        allowed = bool(user and actor and user.id != actor.id)
        self.toggle_button.setEnabled(allowed)
        self.reset_button.setEnabled(allowed)
        self.toggle_button.setText("غیرفعال کردن" if user and user.is_active else "فعال کردن")

    def refresh(self):
        self.users = self.auth.list_users()
        self.table.setRowCount(len(self.users))
        for r, user in enumerate(self.users):
            values = (user.username, fa_text(user.full_name), "مدیر سیستم" if user.is_admin else "کاربر",
                      "فعال" if user.is_active else "غیرفعال", "در انتظار تغییر" if user.must_change_password else "تغییر کرده")
            for c, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(r, c, item)
        self.table.resizeColumnsToContents()
        self.status.setText(f"{fa_number(len(self.users))} حساب کاربری")
        self.update_actions()

    def create_user(self):
        dialog = CreateUserDialog(self.auth, self)
        fit_to_screen(dialog)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.refresh()

    def toggle_user(self):
        user = self.selected_user()
        if not user:
            return
        label = "غیرفعال" if user.is_active else "فعال"
        if QMessageBox.question(self, "تغییر وضعیت", f"حساب {user.username} {label} شود؟") != QMessageBox.StandardButton.Yes:
            return
        try:
            self.auth.set_active(user.id, not user.is_active)
            self.refresh()
        except AuthError as error:
            QMessageBox.warning(self, "مدیریت کاربران", str(error))

    def reset_password(self):
        user = self.selected_user()
        if not user:
            return
        dialog = ResetPasswordDialog(self.auth, user, self)
        fit_to_screen(dialog)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.refresh()
