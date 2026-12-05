"""نماذج دارایی، هزینه‌های تکمیلی و سوابق تحویل."""
from dataclasses import replace
import uuid

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QAbstractSpinBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
    QFormLayout, QFrame, QHBoxLayout, QLabel, QMessageBox, QScrollArea, QSpinBox,
    QTabWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from core.asset_catalog import ASSET_CLASSES, ASSET_GROUPS, is_depreciable
from core.depreciation import Asset, CostEntry, METHOD_SL, METHOD_LABELS, calculate_details
from services.fiscal_service import calculation_details, asset_from_json, period, included_asset, BASELINE_YEAR
from core.presentation import fa_text, fa_number
from database.db_manager import DuplicateAssetError
from ui.widgets import (PersianLineEdit, action_button, dialog_footer, field_grid, fit_to_screen,
                        page_header, persian_locale, section_card)


def money_spin():
    sp = QDoubleSpinBox()
    sp.setLocale(persian_locale())
    sp.setDecimals(0)
    sp.setRange(0, 1e15)
    sp.setGroupSeparatorShown(True)
    sp.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
    sp.setAlignment(Qt.AlignmentFlag.AlignRight)
    return sp


def date_edit():
    edit = PersianLineEdit()
    edit.setPlaceholderText("۱۴۰۵/۰۱/۱۵")
    edit.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
    edit.setAlignment(Qt.AlignmentFlag.AlignRight)
    return edit


class AssetDialog(QDialog):
    def __init__(self, parent=None, asset=None, *, cost_mode=False):
        super().__init__(parent)
        self.original = asset
        self.asset = None
        self.cost_mode = cost_mode
        self.capital_locked = False
        self.setWindowTitle("مشخصات هزینه تکمیلی" if cost_mode else "ویرایش دارایی" if asset else "افزودن دارایی")
        self.resize(820, 880)
        self.setMinimumWidth(700)
        self.code_edit = PersianLineEdit(asset.asset_code if asset else "A-" + uuid.uuid4().hex[:12])
        self.code_edit.setReadOnly(bool(asset))
        self.tag_edit = PersianLineEdit()
        self.tag_edit.setPlaceholderText("مانند ۲/۲۲۲۲۲۲ — ورود بعداً مجاز است")
        self.title_edit = PersianLineEdit()
        self.purchase_edit = date_edit()
        self.operation_edit = date_edit()
        self.operation_edit.setPlaceholderText("اختیاری؛ ملاک استهلاک تاریخ خرید است")
        self.asset_class = QComboBox()
        for key, label in ASSET_CLASSES.items():
            self.asset_class.addItem(label, key)
        if asset and asset.asset_group == "unclassified":
            self.asset_class.addItem("تعیین نشده (اطلاعات قبلی)", "")
        self.group = QComboBox()
        self.account_code = PersianLineEdit()
        self.account_name = PersianLineEdit()
        self.reserve_code = PersianLineEdit()
        self.cost = money_spin()
        self.salvage = money_spin()
        self.prior = money_spin()
        self.prior_months = QSpinBox()
        self.prior_months.setRange(0, 12000)
        self.prior_months.setLocale(persian_locale())
        self.prior_months.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.prior_months.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.prior_months.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute)
        self.method = QComboBox()
        for key, label in METHOD_LABELS.items():
            self.method.addItem(label, key)
        self.rate = QDoubleSpinBox()
        self.life = QDoubleSpinBox()
        for widget in (self.rate, self.life):
            widget.setLocale(persian_locale())
            widget.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
            widget.setAlignment(Qt.AlignmentFlag.AlignRight)
            widget.setRange(0, 100)
            widget.setDecimals(4)
        self.rate.setSuffix(" ٪")
        self.life.setSuffix(" سال")
        self.custody_kind = QComboBox()
        self.custody_kind.addItem("عمومی", "public")
        self.custody_kind.addItem("تحویل به شخص", "person")
        self.custodian_edit = PersianLineEdit()
        self.custody_date = date_edit()
        self.custody_date.setPlaceholderText("تاریخ تحویل / انتقال")

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("ذخیره")
        buttons.button(QDialogButtonBox.StandardButton.Ok).setProperty("role", "primary")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("انصراف")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 18)
        layout.setSpacing(12)
        header, _ = page_header(self.windowTitle(), "", "edit" if asset else "plus")
        layout.addWidget(header)
        self.hint = QLabel("مبالغ به ریال؛ خرید تا پانزدهم از اول همان ماه و از شانزدهم از اول ماه بعد.")
        self.hint.setWordWrap(True)
        self.hint.setObjectName("PageSubtitle")
        layout.addWidget(self.hint)
        pages = QWidget()
        pages.setObjectName("FormPages")
        pages.setStyleSheet("QWidget#FormPages { background: transparent; }")
        pages_layout = QVBoxLayout(pages)
        pages_layout.setContentsMargins(2, 2, 2, 2)
        pages_layout.setSpacing(12)
        identity, identity_layout = section_card("شناسه و طبقه‌بندی", name="file")
        identity_pairs = [("شناسه ورود (ثابت)", self.code_edit), ("شماره برچسب (دستی)", self.tag_edit)]
        if not cost_mode:
            identity_pairs += [("سرفصل اموال", self.asset_class), ("گروه دارایی", self.group)]
        identity_layout.addWidget(field_grid(identity_pairs))
        pages_layout.addWidget(identity)
        purchase, purchase_layout = section_card("شرح و بهای خرید", name="money")
        purchase_layout.addWidget(field_grid(
            [("شرح هزینه" if cost_mode else "شرح دارایی", self.title_edit)], columns=1))
        purchase_pairs = [("تاریخ خرید (شمسی)", self.purchase_edit)]
        if not cost_mode:
            purchase_pairs.append(("تاریخ بهره‌برداری", self.operation_edit))
        purchase_pairs += [("مبلغ هزینه" if cost_mode else "بهای خرید اولیه", self.cost),
                           ("ارزش اسقاط", self.salvage),
                           ("ذخیره قطعی پایان ۱۴۰۴", self.prior),
                           ("ماه‌های محاسبه‌شده تا پایان ۱۴۰۴", self.prior_months)]
        purchase_layout.addWidget(field_grid(purchase_pairs))
        pages_layout.addWidget(purchase)
        if not cost_mode:
            accounts, accounts_layout = section_card("حساب‌های دارایی و ذخیره", name="report")
            accounts_layout.addWidget(field_grid([
                ("کد حساب دارایی", self.account_code), ("نام حساب دارایی", self.account_name),
                ("کد حساب ذخیره", self.reserve_code)]))
            pages_layout.addWidget(accounts)
        depreciation, depreciation_layout = section_card("روش و نرخ استهلاک", name="trend")
        depreciation_layout.addWidget(field_grid([
            ("روش استهلاک", self.method), ("نرخ استهلاک", self.rate), ("عمر مفید", self.life)]))
        pages_layout.addWidget(depreciation)
        if not cost_mode:
            custody, custody_layout = section_card("وضعیت تحویل و بهره‌برداری", name="org")
            custody_layout.addWidget(field_grid([
                ("وضعیت تحویل", self.custody_kind), ("نام تحویل‌گیرنده", self.custodian_edit),
                ("تاریخ تحویل / انتقال", self.custody_date)]))
            pages_layout.addWidget(custody)
        pages_layout.addStretch()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(pages)
        layout.addWidget(scroll, 1)
        footer = QFrame()
        footer.setObjectName("DialogFooter")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(12, 10, 12, 10)
        footer_layout.addStretch()
        footer_layout.addWidget(buttons)
        layout.addWidget(footer)
        self.asset_class.currentIndexChanged.connect(self._groups)
        self.method.currentIndexChanged.connect(self._toggle)
        self.group.currentIndexChanged.connect(self._toggle)
        self.custody_kind.currentIndexChanged.connect(self._custody_toggle)
        self._groups()
        if asset:
            self.asset_class.setCurrentIndex(self.asset_class.findData(ASSET_GROUPS[asset.asset_group][0]))
            self._groups()
            self.group.setCurrentIndex(self.group.findData(asset.asset_group))
            self.tag_edit.setText(asset.tag_number)
            self.title_edit.setText(asset.title)
            self.purchase_edit.setText(asset.purchase_date)
            self.operation_edit.setText(asset.operation_date)
            self.account_code.setText(asset.account_code)
            self.account_name.setText(asset.account_name)
            self.reserve_code.setText(asset.reserve_account_code)
            self.cost.setValue(asset.cost)
            self.salvage.setValue(asset.salvage)
            self.prior.setValue(asset.prior_depreciation)
            self.prior_months.setValue(asset.prior_months)
            self.method.setCurrentIndex(self.method.findData(asset.method))
            self.rate.setValue(asset.rate)
            self.life.setValue(asset.useful_life or (100 / asset.rate if asset.method == METHOD_SL and asset.rate else 0))
            self.custody_kind.setCurrentIndex(self.custody_kind.findData(asset.custody_kind))
            self.custodian_edit.setText(asset.custodian)
            self.custody_date.setText(asset.custody_date)
        self._toggle()
        self._custody_toggle()
        if asset and not cost_mode and parent and hasattr(parent,'db') and parent.db.conn.execute(
                "SELECT 1 FROM fiscal_layers WHERE asset_code=? AND layer_key='base' LIMIT 1",(asset.asset_code,)).fetchone():
            self.lock_capital()

    def lock_capital(self):
        self.capital_locked = True
        for widget in (self.purchase_edit,self.operation_edit,self.cost,self.salvage,self.prior,self.prior_months):
            widget.setEnabled(False)
        self.hint.setText('مبلغ، تاریخ و ذخیره این هزینه در سال بسته‌شده تثبیت شده‌اند؛ نرخ، روش و عمر مفید فقط بر سال‌های باز اثر دارند.')

    def _groups(self):
        self.group.blockSignals(True)
        self.group.clear()
        for key, (asset_class, label, _) in ASSET_GROUPS.items():
            if asset_class == self.asset_class.currentData():
                self.group.addItem(label, key)
        self.group.blockSignals(False)
        self._toggle()

    def _toggle(self):
        depreciable = is_depreciable(self.group.currentData() or "unclassified")
        sl = self.method.currentData() == METHOD_SL
        self.method.setEnabled(depreciable)
        self.life.setEnabled(depreciable and sl)
        self.rate.setEnabled(depreciable and not sl)
        # Keep the opening balance editable when correcting a classification.
        self.prior.setEnabled(not self.capital_locked)
        self.prior_months.setEnabled(depreciable and not self.capital_locked)

    def _custody_toggle(self):
        self.custodian_edit.setEnabled(self.custody_kind.currentData() == "person")

    def accept(self):
        sl = self.method.currentData() == METHOD_SL
        if not self.title_edit.text().strip():
            QMessageBox.warning(self, "شرح", "شرح دارایی یا هزینه را وارد کنید.")
            return
        asset = Asset(
            asset_code=self.code_edit.text(), title=self.title_edit.text(), purchase_date=self.purchase_edit.text(),
            operation_date=self.operation_edit.text(), cost=self.cost.value(), salvage=self.salvage.value(),
            prior_depreciation=self.prior.value(), method=self.method.currentData(),
            rate=self.rate.value(), useful_life=self.life.value() if sl else 0,
            asset_group=self.group.currentData(), tag_number=self.tag_edit.text(),
            account_code=self.account_code.text(), account_name=self.account_name.text(),
            reserve_account_code=self.reserve_code.text(), prior_months=self.prior_months.value(),
            custody_kind=self.custody_kind.currentData(), custodian=self.custodian_edit.text(),
            custody_date=self.custody_date.text(),
            cost_entries=list(self.original.cost_entries) if self.original and not self.cost_mode else [])
        if self.capital_locked:
            for key in ('purchase_date','operation_date','cost','salvage','prior_depreciation','prior_months'):
                setattr(asset,key,getattr(self.original,key))
        try:
            asset.validate()
        except ValueError as error:
            QMessageBox.warning(self, "خطا در ورود اطلاعات", fa_text(error))
            return
        self.asset = asset
        super().accept()


class CostDialog(AssetDialog):
    def __init__(self, parent, asset, entry=None):
        layer = asset.cost_asset(entry) if entry else replace(asset, title="", purchase_date="", operation_date="",
            cost=0, salvage=0, prior_depreciation=0, prior_months=0, cost_entries=[],
            custody_kind="public", custodian="", custody_date="")
        super().__init__(parent, layer, cost_mode=True)
        self.entry_id = entry.entry_id if entry else "C-" + uuid.uuid4().hex[:12]
        self.parent_asset = asset
        self.entry = None
        if entry and parent and hasattr(parent,'window') and parent.window.db.conn.execute('SELECT 1 FROM fiscal_layers WHERE asset_code=? AND layer_key=? LIMIT 1',
                (asset.asset_code,'cost:'+entry.entry_id)).fetchone():
            self.lock_capital()

    def accept(self):
        # Also validate chronology against the original acquisition.
        from core.jalali_util import parse_jalali
        try:
            if parse_jalali(self.purchase_edit.text()) < parse_jalali(self.parent_asset.purchase_date):
                raise ValueError("تاریخ هزینه تکمیلی نمی‌تواند پیش از خرید اولیه باشد.")
        except ValueError as error:
            QMessageBox.warning(self, "تاریخ هزینه", fa_text(error))
            return
        super().accept()
        if self.asset:
            self.entry = CostEntry(self.entry_id, self.asset.title, self.asset.purchase_date, self.asset.cost,
                self.asset.salvage, self.asset.prior_depreciation, self.asset.method, self.asset.rate,
                self.asset.useful_life, self.asset.prior_months)


class AssetDetailsDialog(QDialog):
    def __init__(self, window, code):
        super().__init__(window)
        self.window = window
        self.code = code
        self.setWindowTitle("جزئیات هزینه‌ها و تحویل دارایی")
        self.resize(1120, 780)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 18)
        layout.setSpacing(12)
        header, self.heading = page_header("جزئیات دارایی", "خرید اولیه، هزینه‌های تکمیلی و سوابق تحویل", "file")
        layout.addWidget(header)
        tabs = QTabWidget()
        cost_page = QWidget()
        cost_layout = QVBoxLayout(cost_page)
        cost_layout.setContentsMargins(2, 6, 2, 2)
        hint = QLabel("خرید اولیه و هر هزینه تکمیلی مستقل محاسبه می‌شوند؛ مجموع در ردیف اصلی دارایی نمایش داده می‌شود.")
        hint.setWordWrap(True)
        cost_layout.addWidget(hint)
        self.cost_table = QTableWidget()
        self.cost_table.setColumnCount(8)
        self.cost_table.setHorizontalHeaderLabels(["شرح", "تاریخ خرید", "مبلغ", "ذخیره ابتدای دوره", "عمر مفید",
            "ماه‌های مشمول", "استهلاک سال", "ارزش دفتری پایان سال"])
        self.cost_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.cost_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.cost_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        cost_layout.addWidget(self.cost_table)
        actions = QHBoxLayout()
        actions.addWidget(action_button("افزودن هزینه / ارتقا", self.add_cost, "plus", "primary"))
        actions.addWidget(action_button("ویرایش هزینه انتخابی", self.edit_cost, "edit"))
        actions.addWidget(action_button("حذف هزینه انتخابی", self.delete_cost, "delete", "danger"))
        cost_layout.addLayout(actions)
        tabs.addTab(cost_page, "هزینه‌های دارایی")
        custody_page = QWidget()
        custody_layout = QVBoxLayout(custody_page)
        self.custody_table = QTableWidget()
        self.custody_table.setColumnCount(3)
        self.custody_table.setHorizontalHeaderLabels(["وضعیت", "تحویل‌گیرنده", "تاریخ تحویل / انتقال"])
        self.custody_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        custody_layout.addWidget(self.custody_table)
        custody_layout.addWidget(action_button("ثبت انتقال / تغییر تحویل‌گیرنده", self.transfer, "edit", "primary"))
        tabs.addTab(custody_page, "سوابق تحویل")
        layout.addWidget(tabs)
        footer = QFrame()
        footer.setObjectName("DialogFooter")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(12, 10, 12, 10)
        footer_layout.addStretch()
        footer_layout.addWidget(action_button("بستن", self.accept))
        layout.addWidget(footer)
        self.reload()

    def reload(self):
        self.asset = self.window.db.get_asset(self.code)
        self.readonly = bool(period(self.window.db.conn,self.window.year.value()))
        if self.readonly:
            row = self.window.db.conn.execute('SELECT asset_json FROM fiscal_assets WHERE fiscal_year=? AND asset_code=?',
                (self.window.year.value(),self.code)).fetchone()
            self.asset = asset_from_json(row[0])
        elif self.window.year.value()==BASELINE_YEAR:
            self.asset = included_asset(self.asset,BASELINE_YEAR)
        self.heading.setText(fa_text(self.asset.title or self.code))
        details = calculation_details(self.window.db.conn,self.asset,self.window.year.value())
        by_key = {key:(layer,result) for key,layer,result in details}
        ordered_keys = ['base']+['cost:'+e.entry_id for e in self.asset.cost_entries]
        self.cost_table.setRowCount(len(ordered_keys))
        for row,key in enumerate(ordered_keys):
            layer,result = by_key[key]
            values = ["خرید اولیه: " + layer.title if row == 0 else layer.title, layer.purchase_date,
                layer.cost, result.accumulated_start, layer.useful_life, result.months_active,
                result.depreciation, result.book_value_end]
            for col, value in enumerate(values):
                if self.window.year.value()==BASELINE_YEAR and col in (5,6):
                    value = '—'
                text = fa_number(value, 0, True) if col in (2, 3, 6, 7) else fa_text(value)
                self.cost_table.setItem(row, col, QTableWidgetItem(text))
        self.cost_table.resizeColumnsToContents()
        history = self.window.db.custody_history(self.code)
        if self.readonly:
            history = [record for record in history if record['effective_date'][:4]<=str(self.window.year.value())]
        self.custody_table.setRowCount(len(history))
        for row, record in enumerate(history):
            for col, value in enumerate(["عمومی" if record["custody_kind"] == "public" else "شخص",
                record["custodian"] or "عمومی", record["effective_date"]]):
                self.custody_table.setItem(row, col, QTableWidgetItem(fa_text(value)))
        self.custody_table.resizeColumnsToContents()

    def _cost_dialog(self, entry=None):
        if self.readonly:
            QMessageBox.information(self,'سال بسته‌شده','این سوابق قطعی هستند؛ برای تغییر شرایط، سال باز را انتخاب کنید.')
            return
        if not self.window._ensure_session():
            return
        dialog = CostDialog(self, self.asset, entry)
        fit_to_screen(dialog)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            try:
                self.window.db.save_cost_entry(self.code, dialog.entry)
            except (ValueError, DuplicateAssetError) as error:
                QMessageBox.warning(self, "ثبت هزینه", fa_text(error))
                return
            self.window.refresh()
            self.reload()

    def add_cost(self):
        self._cost_dialog()

    def edit_cost(self):
        row = self.cost_table.currentRow()
        if row <= 0:
            QMessageBox.information(self, "ویرایش", "خرید اولیه از فرم اصلی ویرایش می‌شود؛ یک هزینه تکمیلی را انتخاب کنید.")
            return
        self._cost_dialog(self.asset.cost_entries[row - 1])

    def delete_cost(self):
        if self.readonly:
            return
        if not self.window._ensure_session():
            return
        row = self.cost_table.currentRow()
        if row <= 0:
            return
        if QMessageBox.question(self, "حذف هزینه", "هزینه انتخابی حذف شود؟") == QMessageBox.StandardButton.Yes:
            try:
                self.window.db.delete_cost_entry(self.code, self.asset.cost_entries[row - 1].entry_id)
            except ValueError as error:
                QMessageBox.warning(self,'حذف هزینه',fa_text(error))
                return
            self.window.refresh()
            self.reload()

    def transfer(self):
        if self.readonly:
            QMessageBox.information(self,'سال بسته‌شده','برای ثبت انتقال، سال باز را انتخاب کنید.')
            return
        if not self.window._ensure_session():
            return
        dialog = CustodyDialog(self, self.asset)
        fit_to_screen(dialog)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            try:
                self.window.db.update_asset(dialog.asset)
            except (ValueError, DuplicateAssetError) as error:
                QMessageBox.warning(self, "ثبت انتقال", fa_text(error))
                return
            self.window.refresh()
            self.reload()


class CustodyDialog(QDialog):
    def __init__(self, parent, asset):
        super().__init__(parent)
        self.original = asset
        self.asset = None
        self.setWindowTitle("ثبت تحویل / انتقال دارایی")
        self.resize(620, 430)
        self.kind = QComboBox()
        self.kind.addItem("عمومی", "public")
        self.kind.addItem("تحویل به شخص", "person")
        self.kind.setCurrentIndex(self.kind.findData(asset.custody_kind))
        self.person = PersianLineEdit(asset.custodian)
        self.date = date_edit()
        self.kind.currentIndexChanged.connect(lambda: self.person.setEnabled(self.kind.currentData() == "person"))
        self.person.setEnabled(asset.custody_kind == "person")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 18)
        layout.setSpacing(12)
        header, _ = page_header(fa_text(asset.title or asset.asset_code), "ثبت وضعیت تحویل و تحویل‌گیرنده جدید", "org")
        layout.addWidget(header)
        card, card_layout = section_card("مشخصات انتقال", name="edit")
        card_layout.addWidget(field_grid([
            ("وضعیت جدید", self.kind), ("تحویل‌گیرنده جدید", self.person),
            ("تاریخ تحویل / انتقال", self.date)], columns=1))
        layout.addWidget(card)
        layout.addStretch()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("ثبت انتقال")
        buttons.button(QDialogButtonBox.StandardButton.Ok).setProperty("role", "primary")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("انصراف")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        footer = QFrame()
        footer.setObjectName("DialogFooter")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(12, 10, 12, 10)
        footer_layout.addStretch()
        footer_layout.addWidget(buttons)
        layout.addWidget(footer)

    def accept(self):
        self.asset = replace(self.original, custody_kind=self.kind.currentData(), custodian=self.person.text(),
                             custody_date=self.date.text())
        try:
            if not self.date.text().strip():
                raise ValueError("تاریخ تحویل / انتقال لازم است.")
            self.asset.validate()
        except ValueError as error:
            self.asset = None
            QMessageBox.warning(self, "ثبت انتقال", fa_text(error))
            return
        super().accept()
