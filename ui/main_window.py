"""پنجره اصلی: جدول دارایی‌ها، جستجوی لحظه‌ای، فرم ثبت/ویرایش، ایمپورت و اکسپورت."""
from __future__ import annotations

from PyQt6.QtCore import (QAbstractTableModel, QModelIndex, QIdentityProxyModel, QEventLoop, QRectF,
                          QTimer, Qt, pyqtSignal)
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPixmap
from PyQt6.QtWidgets import (
    QAbstractItemView, QAbstractSpinBox, QComboBox, QDialog, QFrame, QGraphicsDropShadowEffect,
    QHBoxLayout, QLabel, QHeaderView, QLineEdit, QMainWindow, QMenu, QMessageBox, QSpinBox,
    QStackedWidget, QStyle, QStyledItemDelegate, QTableView, QToolButton, QVBoxLayout, QWidget,
    QProgressBar,
)

from core.depreciation import METHOD_LABELS, Asset
from services.asset_pages import CalculationJob, PageReader, fully_depreciated_at_opening
from core.jalali_util import current_jalali_year, normalize_text
from core.presentation import fa_number, fa_text, today_label
from database.db_manager import DatabaseManager, DuplicateAssetError
from services import io_service
from ui.organization_dialog import OrganizationDialog
from ui.report_dialog import ReportDialog
from ui.widgets import (
    MetricCard, PersianLineEdit, action_button, fit_to_screen, icon, persian_locale, rail_button,
)
from ui.widgets import PersianFileDialog as QFileDialog
from services.auth_service import AuthError
from ui.auth_dialogs import ChangePasswordDialog, UsersDialog
from ui.backup_dialog import BackupDialog
from services.backup_service import BackupError
from core.product import COPYRIGHT, PUBLISHER, VERSION
from services.license_service import LicenseError
from ui.license_dialog import LicenseDialog
from ui.update_dialog import UpdateDialog
from ui.asset_dialogs import AssetDialog, AssetDetailsDialog
from core.asset_catalog import ASSET_CLASSES, ASSET_GROUPS

HEADERS = [header for header, _ in io_service.EXPORT_COLUMNS]
HEADERS[0] = "شناسه ورود"
MONEY_COLS = {i for i, (_, kind) in enumerate(io_service.EXPORT_COLUMNS) if kind == "money"}
NUMERIC_COLS = {i for i, (_, kind) in enumerate(io_service.EXPORT_COLUMNS) if kind in ("money", "rate", "int")}
COL_YEAR_DEP = 12
ASSET_ROLE = Qt.ItemDataRole.UserRole + 10
RESULT_ROLE = Qt.ItemDataRole.UserRole + 11

GROUP_TONES = {
    "movable": ("#e4f3f8", "#0a6270"),
    "immovable": ("#eaeefb", "#3f5aa6"),
    "intangible": ("#fbf0e4", "#99651b"),
}
METHOD_TONES = {
    "SL": ("#e4f3f5", "#0a6270"),
    "DB": ("#eaf0fb", "#3d5f9e"),
    "NONE": ("#f0f3f7", "#6b7d91"),
}


def _class_of(asset):
    entry = ASSET_GROUPS.get(getattr(asset, "asset_group", "") or "")
    return entry[0] if entry else "movable"


def _status_of(asset, result):
    """(برچسب، رنگ پس‌زمینه، رنگ متن) وضعیت استهلاک ردیف."""
    if not asset.depreciable:
        return "بدون استهلاک", "#fff1e2", "#a46812"
    book = getattr(result, "book_value_end", None)
    if book is not None and book <= asset.salvage + 0.5:
        return "مستهلک‌شده", "#eef3f8", "#5f7590"
    return "فعال", "#e3f6ee", "#16805f"


def _build(asset: Asset, res) -> tuple:
    return tuple(io_service._export_row(asset, res))


class AssetTableModel(QAbstractTableModel):
    def __init__(self) -> None:
        super().__init__()
        self.rows: list[tuple[Asset, object]] = []
        self._cache: list[tuple] = []
        self._blobs: list[str] = []

    def set_rows(self, rows, values=None) -> None:
        self.beginResetModel()
        self.rows = rows
        self._cache = values if values is not None else [_build(a, r) for a, r in rows]
        self._blobs = [
            normalize_text(" ".join(str(x) for x in c if x is not None))
            for c in self._cache
        ]
        self.endResetModel()

    def blob(self, row: int) -> str:
        return self._blobs[row]

    def method_key(self, row: int) -> str:
        asset = self.rows[row][0]
        return asset.method if asset.depreciable else "NONE"

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(HEADERS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            words = HEADERS[section].split()
            lines = [""]
            for word in words:
                if len(lines[-1]) + len(word) > 19:
                    lines.append(word)
                else:
                    lines[-1] += (" " if lines[-1] else "") + word
            return "\n".join(lines)
        return None

    @staticmethod
    def _fmt(col: int, v) -> str:
        if v is None:
            return ""
        if col in MONEY_COLS:
            return fa_number(v, decimals=0, grouped=True)
        if col in (9, 10):
            return fa_number(v)
        return fa_text(v)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        col = index.column()
        v = self._cache[index.row()][col]
        if role == Qt.ItemDataRole.DisplayRole:
            return self._fmt(col, v)
        if role == Qt.ItemDataRole.UserRole:   # مقدار خام برای مرتب‌سازی عددی
            return v if v is not None else (0 if col in NUMERIC_COLS else "")
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return Qt.AlignmentFlag.AlignCenter.value
        if role == ASSET_ROLE:
            return self.rows[index.row()][0]
        if role == RESULT_ROLE:
            return self.rows[index.row()][1]
        return None


class AssetCellsDelegate(QStyledItemDelegate):
    """برچسب‌های رنگی گروه/روش، ردیف دوخطی شرح و نشان وضعیت در جدول دارایی‌ها."""

    def _fill(self, painter, option, index):
        if option.state & QStyle.StateFlag.State_Selected:
            color = QColor("#e4f3f5")
        elif index.row() % 2:
            color = QColor("#f8fbfd")
        else:
            color = QColor("#ffffff")
        painter.fillRect(option.rect, color)

    def _chip(self, painter, rect, text, background, foreground):
        font = QFont(painter.font())
        font.setPointSizeF(max(8.0, font.pointSizeF() - 1.0))
        painter.setFont(font)
        width = min(rect.width() - 10, QFontMetrics(font).horizontalAdvance(text) + 20)
        pill = QRectF(rect.right() - width - 6, rect.center().y() - 12, width, 24)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(background))
        painter.drawRoundedRect(pill, 9, 9)
        painter.setPen(QColor(foreground))
        painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, text)

    def paint(self, painter, option, index):
        column = index.column()
        if column not in (1, 8, 16, 18):
            super().paint(painter, option, index)
            return
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        self._fill(painter, option, index)
        asset = index.data(ASSET_ROLE)
        result = index.data(RESULT_ROLE)
        if column == 1 and asset is not None:
            title_font = QFont(painter.font())
            title_font.setBold(True)
            painter.setFont(title_font)
            painter.setPen(QColor("#14243b"))
            title_rect = option.rect.adjusted(8, 6, -8, -option.rect.height() // 2 + 2)
            painter.drawText(title_rect, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                             index.data() or "")
            sub_font = QFont(painter.font())
            sub_font.setBold(False)
            sub_font.setPointSizeF(max(8.0, sub_font.pointSizeF() - 1.0))
            painter.setFont(sub_font)
            painter.setPen(QColor("#8496ab"))
            custody = fa_text(asset.custodian) if asset.custody_kind == "person" and asset.custodian else "تحویل عمومی"
            sub_rect = option.rect.adjusted(8, option.rect.height() // 2, -8, -5)
            painter.drawText(sub_rect, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, custody)
        elif column == 18 and asset is not None:
            tones = GROUP_TONES.get(_class_of(asset), GROUP_TONES["movable"])
            self._chip(painter, option.rect, index.data() or "تعیین نشده", *tones)
        elif column == 8:
            key = asset.method if asset is not None and asset.depreciable else "NONE"
            self._chip(painter, option.rect, index.data() or "", *METHOD_TONES.get(key, METHOD_TONES["NONE"]))
        elif column == 16:
            font = QFont(painter.font())
            font.setPointSizeF(max(8.5, font.pointSizeF() - 0.5))
            painter.setFont(font)
            painter.setPen(QColor("#425a73"))
            text_rect = option.rect.adjusted(18, 0, -6, 0)
            painter.drawText(text_rect, Qt.AlignmentFlag.AlignCenter, index.data() or "—")
            if asset is not None:
                _label, _green, gray = _status_of(asset, result)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(gray))
                painter.drawEllipse(QRectF(option.rect.right() - 15, option.rect.center().y() - 3.5, 7, 7))
        painter.restore()


class AssetFilterProxy(QIdentityProxyModel):
    sortRequested = pyqtSignal(int, object)

    def sort(self, column, order=Qt.SortOrder.AscendingOrder):
        self.sortRequested.emit(column, order)


class MainWindow(QMainWindow):
    logoutRequested = pyqtSignal()
    databaseRestored = pyqtSignal(object)
    updateRequested = pyqtSignal(object)
    closed = pyqtSignal()

    def __init__(self, db: DatabaseManager, auth=None, backup_service=None, license_service=None) -> None:
        super().__init__()
        self.db = db
        self.reader = None
        self.job = None
        self.loading = False
        self.page_number = 0
        self.page_size = 100
        self.sort_column = 0
        self.sort_descending = False
        self.total_count = self.matched_count = 0
        self.auth = auth
        self.backup_service = backup_service
        self.license_service = license_service
        self.user = auth.current_user if auth else None
        if auth and self.user is None:
            raise AuthError("برای باز کردن برنامه ابتدا ورود را تکمیل کنید.")
        self.setWindowTitle("محاسبه استهلاک دارایی‌های ثابت — ماده ۱۴۹ ق.م.م")
        self.resize(1440, 880)
        self.setMinimumSize(1080, 680)

        self.model = AssetTableModel()
        self.proxy = AssetFilterProxy()
        self.proxy.setSourceModel(self.model)
        self.proxy.sortRequested.connect(self._sort_page)

        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setSortingEnabled(True)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.verticalHeader().setDefaultSectionSize(52)
        self.table.horizontalHeader().setMinimumSectionSize(95)
        self.table.horizontalHeader().setFixedHeight(54)
        self.table.setFrameShape(QFrame.Shape.NoFrame)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.table.horizontalHeader().setStretchLastSection(False)
        # Keep logical indexes stable for sorting/reporting, while prioritizing daily-use fields visually.
        header = self.table.horizontalHeader()
        visible_columns = (16, 1, 18, 8, 4, 12, 14, 0)
        for visual, logical in enumerate(visible_columns):
            header.moveSection(header.visualIndex(logical), visual)
        for logical in range(len(HEADERS)):
            if logical not in visible_columns:
                self.table.setColumnHidden(logical, True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.setItemDelegate(AssetCellsDelegate(self.table))
        self.table.doubleClicked.connect(lambda _idx: self.edit_asset())

        self.search = PersianLineEdit()
        self.search.setPlaceholderText("جستجو در برچسب، شرح، گروه، حساب، تحویل‌گیرنده …")
        self.search.setClearButtonEnabled(True)
        self.search.addAction(icon("search"), QLineEdit.ActionPosition.LeadingPosition)
        self.method_filter = QComboBox()
        self.method_filter.addItem("همه روش‌ها", "")
        for key, label in METHOD_LABELS.items():
            self.method_filter.addItem(label, key)
        self.method_filter.addItem("غیرمشمول استهلاک", "NONE")
        self.class_filter = QComboBox()
        self.class_filter.addItem("همه سرفصل‌ها", "")
        for key, label in ASSET_CLASSES.items():
            self.class_filter.addItem(label, key)
        self.year = QSpinBox()
        self.year.setLocale(persian_locale())
        self.year.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.year.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.year.setRange(1404, 1600)
        self.year.setValue(max(1405, current_jalali_year()))
        self.year.setFixedWidth(110)
        self.method_filter.setMinimumWidth(150)
        self.method_filter.setProperty("role", "filter")
        self.class_filter.setProperty("role", "filter")

        central = QWidget()
        central.setObjectName("Workspace")
        root = QHBoxLayout(central)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(0)
        sheet = QFrame()
        sheet.setObjectName("Sheet")
        sheet_shadow = QGraphicsDropShadowEffect(sheet)
        sheet_shadow.setBlurRadius(34)
        sheet_shadow.setOffset(0, 8)
        sheet_shadow.setColor(QColor(16, 36, 55, 46))
        sheet.setGraphicsEffect(sheet_shadow)
        root.addWidget(sheet)
        shell = QHBoxLayout(sheet)
        shell.setContentsMargins(10, 10, 10, 10)
        shell.setSpacing(16)
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(88)
        navigation = QVBoxLayout(sidebar)
        navigation.setContentsMargins(8, 16, 8, 14)
        navigation.setSpacing(6)
        mark = QLabel()
        mark.setObjectName("BrandMark")
        mark.setFixedSize(46, 46)
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mark.setPixmap(icon("logo", "white").pixmap(25, 25))
        mark.setToolTip("اموال — مدیریت دارایی و استهلاک")
        brand_row = QHBoxLayout()
        brand_row.addStretch()
        brand_row.addWidget(mark)
        brand_row.addStretch()
        navigation.addLayout(brand_row)
        navigation.addSpacing(14)
        rule = QFrame()
        rule.setObjectName("SidebarRule")
        rule.setFixedHeight(1)
        navigation.addWidget(rule)
        navigation.addSpacing(10)
        for text, slot, name, active in (
                ("داشبورد دارایی‌ها", lambda: self.table.setFocus(), "grid", True),
                ("گزارش‌ساز", self.open_report, "report", False),
                ("بستن سال و سوابق", self.open_fiscal_periods, "file", False),
                ("بررسی سلامت داده", self.open_health, "check", False),
                ("مشخصات سازمان", self.edit_organization, "org", False)):
            navigation.addWidget(rail_button(text, slot, name, active), 0, Qt.AlignmentFlag.AlignHCenter)
        navigation.addSpacing(8)
        rule = QFrame()
        rule.setObjectName("SidebarRule")
        rule.setFixedHeight(1)
        navigation.addWidget(rule)
        navigation.addSpacing(8)
        for text, slot, name in (("ورود اکسل / سی‌اس‌وی", self.import_file, "import"),
                                  ("نواقص ورود", self.open_import_drafts, "file"),
                                  ("خروجی سریع اکسل", self.export_file, "export"),
                                  ("قالب خالی ورود", self.export_sample, "file")):
            navigation.addWidget(rail_button(text, slot, name), 0, Qt.AlignmentFlag.AlignHCenter)
        navigation.addStretch()
        footer = QLabel("ماده ۱۴۹ ق.م.م")
        footer.setObjectName("SidebarFooter")
        footer.setAlignment(Qt.AlignmentFlag.AlignCenter)
        footer.setWordWrap(True)
        navigation.addWidget(footer)
        version = QLabel(f"نسخه {fa_text(VERSION)}")
        version.setObjectName("SidebarVersion")
        version.setAlignment(Qt.AlignmentFlag.AlignCenter)
        navigation.addWidget(version)
        shell.addWidget(sidebar)
        content = QVBoxLayout()
        content.setSpacing(10)
        content.setContentsMargins(4, 2, 4, 4)
        header = QHBoxLayout()
        header.setSpacing(12)
        self.org_avatar = QLabel("ا")
        self.org_avatar.setObjectName("Avatar")
        self.org_avatar.setFixedSize(48, 48)
        self.org_avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        header.addWidget(self.org_avatar)
        titles = QVBoxLayout()
        titles.setSpacing(2)
        title = QLabel("دارایی‌های ثابت")
        title.setObjectName("PageTitle")
        titles.addWidget(title)
        self.org_name = QLabel()
        self.org_name.setObjectName("Muted")
        titles.addWidget(self.org_name)
        header.addLayout(titles)
        header.addStretch()
        self.year_badge = QLabel()
        self.year_badge.setObjectName("YearBadge")
        self.year_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.year_badge.setText(f"سال مالی {fa_number(self.year.value())}")
        header.addWidget(self.year_badge)
        date = QLabel(today_label())
        date.setObjectName("DateBadge")
        date.setAlignment(Qt.AlignmentFlag.AlignCenter)
        header.addWidget(date)
        self.account_menu = None
        if self.user:
            account = QToolButton()
            account.setObjectName("AccountChip")
            account.setText(fa_text(self.user.full_name) or self.user.username)
            account.setToolTip(f"حساب {self.user.username}")
            account.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            account.setCursor(Qt.CursorShape.PointingHandCursor)
            self.account_menu = QMenu(account)
            self.account_menu.addAction("تغییر رمز عبور", self.change_account_password)
            if self.user.is_admin:
                self.account_menu.addAction("مدیریت کاربران", self.manage_users)
                if self.backup_service:
                    self.account_menu.addAction("پشتیبان‌گیری و بازیابی", self.open_backups)
                self.account_menu.addAction("به‌روزرسانی برنامه", self.open_updates)
            if self.license_service:
                self.account_menu.addAction("مجوز و فعال‌سازی", self.open_license)
            self.account_menu.addAction("درباره برنامه", self.about_program)
            self.account_menu.addSeparator()
            self.account_menu.addAction("خروج از حساب", self.logoutRequested.emit)
            account.setMenu(self.account_menu)
            header.addWidget(account)
        content.addLayout(header)
        metrics = QHBoxLayout()
        metrics.setSpacing(14)
        self.count_card = MetricCard("تعداد دارایی‌ها", "مطابق جستجو و فیلتر فعلی", "grid")
        self.cost_card = MetricCard("بهای تمام‌شده", "جمع بهای خرید و هزینه‌های تکمیلی", unit="ریال")
        self.dep_card = MetricCard("استهلاک سال مالی", "جمع مبالغ • ریال", accent=True, unit="ریال")
        for card in (self.count_card, self.cost_card, self.dep_card):
            metrics.addWidget(card, 1)
        metrics.setSpacing(12)
        content.addLayout(metrics)
        table_card = QFrame()
        table_card.setObjectName("Card")
        table_layout = QVBoxLayout(table_card)
        table_layout.setContentsMargins(16, 12, 16, 8)
        table_layout.setSpacing(10)
        actions = QHBoxLayout()
        table_titles = QVBoxLayout()
        table_title = QLabel("فهرست دارایی‌ها")
        table_title.setObjectName("SectionTitle")
        table_titles.addWidget(table_title)
        self.table_note = QLabel()
        self.table_note.setWordWrap(True)
        self.table_note.setObjectName("Muted")
        table_titles.addWidget(self.table_note)
        actions.addLayout(table_titles)
        actions.addStretch()
        self.edit_button = action_button("ویرایش", self.edit_asset, "edit")
        self.delete_button = action_button("حذف", self.delete_assets, "delete", "danger")
        self.details_button = action_button("هزینه‌ها و تحویل", self.open_asset_details, "file")
        actions.addWidget(self.delete_button)
        actions.addWidget(self.details_button)
        actions.addWidget(self.edit_button)
        actions.addWidget(action_button("افزودن دارایی", self.add_asset, "plus", "primary"))
        table_layout.addLayout(actions)

        bar = QHBoxLayout()
        bar.setSpacing(9)
        bar.addWidget(self.search, 1)
        bar.addWidget(self.method_filter)
        bar.addWidget(self.class_filter)
        bar.addSpacing(4)
        bar.addWidget(QLabel("سال مالی:"))
        bar.addWidget(self.year)
        self.clear_button = action_button("پاک کردن فیلترها", self.clear_filters, None, "ghost")
        bar.addWidget(self.clear_button)

        table_layout.addLayout(bar)
        self.table_stack = QStackedWidget()
        self.table_stack.addWidget(self.table)
        empty = QWidget()
        empty_layout = QVBoxLayout(empty)
        empty_layout.addStretch()
        self.empty_title = QLabel("هنوز دارایی ثبت نشده است")
        self.empty_title.setObjectName("SectionTitle")
        self.empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(self.empty_title)
        self.empty_hint = QLabel()
        self.empty_hint.setObjectName("Muted")
        self.empty_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(self.empty_hint)
        empty_layout.addStretch()
        self.table_stack.addWidget(empty)
        self.table_stack.setMinimumHeight(120)
        table_layout.addWidget(self.table_stack, 1)
        paging = QHBoxLayout()
        self.first_button = action_button("اول", lambda: self.go_page(0))
        self.previous_button = action_button("قبل", lambda: self.go_page(self.page_number - 1))
        self.next_button = action_button("بعد", lambda: self.go_page(self.page_number + 1))
        self.last_button = action_button("آخر", lambda: self.go_page(self.page_count - 1))
        for button in (self.first_button, self.previous_button, self.next_button, self.last_button):
            button.setProperty("role", "pager")
        self.page_spin = QSpinBox()
        self.page_spin.setLocale(persian_locale())
        self.page_spin.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.page_spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.page_spin.setMinimum(1)
        self.page_spin.setFixedWidth(64)
        self.page_spin.valueChanged.connect(lambda value: self.go_page(value - 1))
        self.pages_label = QLabel()
        for widget in (self.first_button, self.previous_button, self.page_spin, self.pages_label,
                       self.next_button, self.last_button):
            paging.addWidget(widget)
        paging.addStretch()
        paging.addWidget(QLabel("ردیف در صفحه:"))
        self.page_sizes = QComboBox()
        for size in (50, 100, 200):
            self.page_sizes.addItem(fa_number(size), size)
        self.page_sizes.setCurrentIndex(1)
        self.page_sizes.currentIndexChanged.connect(self._change_page_size)
        paging.addWidget(self.page_sizes)
        table_layout.addLayout(paging)
        self.calculation_progress = QProgressBar()
        self.calculation_progress.setTextVisible(False)
        self.calculation_progress.setMaximumHeight(6)
        table_layout.addWidget(self.calculation_progress)
        content.addWidget(table_card, 1)
        strip = QFrame()
        strip.setObjectName("StatusStrip")
        strip_layout = QHBoxLayout(strip)
        strip_layout.setContentsMargins(14, 8, 14, 8)
        strip_layout.setSpacing(10)
        info = QLabel()
        info.setPixmap(icon("help", "#8a9cb0").pixmap(18, 18))
        strip_layout.addWidget(info)
        self.asset_hint = QLabel()
        self.asset_hint.setObjectName("Hint")
        self.asset_hint.setWordWrap(True)
        strip_layout.addWidget(self.asset_hint, 1)
        self.refresh_button = action_button("بازخوانی", self.refresh, "refresh", "soft")
        strip_layout.addWidget(self.refresh_button)
        content.addWidget(strip)
        shell.addLayout(content, 1)
        self.setCentralWidget(central)

        self.search.textChanged.connect(self._apply_filter)
        self.method_filter.currentIndexChanged.connect(self._apply_filter)
        self.class_filter.currentIndexChanged.connect(self._apply_filter)
        self.year.valueChanged.connect(self.refresh)
        self.table.selectionModel().selectionChanged.connect(self._update_selection)
        self._update_selection()
        self._update_organization_header()
        self.refresh()
        if self.auth:
            self.session_timer = QTimer(self)
            self.session_timer.setInterval(30_000)
            self.session_timer.timeout.connect(self._ensure_session)
            self.session_timer.start()

    def closeEvent(self, event):
        self._stop_calculation()
        if self.auth:
            self.session_timer.stop()
        super().closeEvent(event)
        if event.isAccepted():
            self.closed.emit()

    def _ensure_session(self):
        if self.license_service:
            try:
                self.license_service.require_valid()
            except LicenseError:
                self.logoutRequested.emit()
                return False
        if self.auth and self.auth.current_user is None:
            self.logoutRequested.emit()
            return False
        return True

    def open_license(self):
        if self._ensure_session():
            dialog = LicenseDialog(self.license_service, self)
            fit_to_screen(dialog)
            dialog.exec()

    def about_program(self):
        QMessageBox.information(self, "درباره برنامه",
            f"مدیریت اموال و محاسبه استهلاک\nنسخه {fa_text(VERSION)}\nمالک: {PUBLISHER}\n{COPYRIGHT}")

    def open_updates(self):
        if not self._ensure_session() or not self.auth or not self.auth.current_user.is_admin:
            return
        dialog = UpdateDialog(self)
        fit_to_screen(dialog)
        dialog.exec()
        if dialog.prepared:
            self.updateRequested.emit(dialog.prepared)

    def change_account_password(self):
        if not self.auth or not self._ensure_session():
            return
        dialog = ChangePasswordDialog(self.auth, self)
        fit_to_screen(dialog)
        dialog.exec()

    def manage_users(self):
        if not self.auth or not self._ensure_session():
            return
        try:
            self.auth.list_users()
            dialog = UsersDialog(self.auth, self)
        except AuthError as error:
            QMessageBox.warning(self, "مدیریت کاربران", str(error))
            return
        fit_to_screen(dialog)
        dialog.exec()

    def open_backups(self):
        if not self.backup_service or not self._ensure_session():
            return
        try:
            dialog = BackupDialog(self.backup_service, self)
        except BackupError as error:
            QMessageBox.warning(self, "پشتیبان‌گیری", str(error))
            return
        fit_to_screen(dialog)
        dialog.exec()

        if dialog.restore_result is not None:
            self.databaseRestored.emit(dialog.restore_result)

    # ---------- داده ----------
    def open_fiscal_periods(self):
        if not self._ensure_session():
            return
        from ui.fiscal_dialog import FiscalDialog
        dialog = FiscalDialog(self)
        fit_to_screen(dialog)
        dialog.exec()

    def fiscal_report_context(self):
        if self.reader and self.reader.period:
            row = self.reader.period
            if row['kind']=='baseline':
                return 'مانده قطعی واردشده پایان ۱۴۰۴؛ جزئیات استهلاک سال ۱۴۰۴ در فایل افتتاحیه موجود نیست'
            from services.fiscal_service import closed_at_label
            return f"سال بسته‌شده | زمان ثبت محلی: {closed_at_label(row['closed_at'])} | نسخه فرمول: {row['formula_version']}"
        return 'سال باز — محاسبه قابل بازبینی؛ نتیجه هنوز قطعی نشده است'

    def _stop_calculation(self):
        if self.job:
            self.job.requestInterruption()
            self.job.wait()
        if self.reader:
            self.reader.close()
            self.reader = None
        if self.job:
            self.job.folder.cleanup()
            self.job.deleteLater()
            self.job = None
        self.loading = False

    def clear_filters(self):
        for widget in (self.search, self.method_filter, self.class_filter):
            widget.blockSignals(True)
        self.search.clear()
        self.method_filter.setCurrentIndex(0)
        self.class_filter.setCurrentIndex(0)
        for widget in (self.search, self.method_filter, self.class_filter):
            widget.blockSignals(False)
        self._apply_filter()

    def refresh(self, *_):
        self.year_badge.setText(f"سال مالی {fa_number(self.year.value())}")
        self._stop_calculation()
        self.loading = True
        self.model.set_rows([])
        self.total_count = self.matched_count = 0
        self.page_number = 0
        self.calculation_progress.setRange(0, 0)
        self.calculation_progress.show()
        self.table_note.setText("آماده‌سازی و محاسبه مرحله‌ای اطلاعات…")
        for card in (self.count_card, self.cost_card, self.dep_card):
            card.value.setText("…")
            card.set_chip("")
            card.set_progress(None)
        job = CalculationJob(self.db, self.year.value(), self)
        self.job = job
        job.progress.connect(self._calculation_progress)
        job.ready.connect(self._calculation_ready)
        job.failed.connect(self._calculation_failed)
        job.start()

    def _calculation_progress(self, done, total):
        job = self.sender()
        if job is None or job is not self.job:
            return
        self.calculation_progress.setRange(0, max(1, total))
        self.calculation_progress.setValue(done)
        self.table_note.setText(f"محاسبه {fa_number(done)} از {fa_number(total)} دارایی — پردازش دسته‌ای")

    def _calculation_ready(self):
        job = self.sender()
        if job is None or job is not self.job:
            return
        self.reader = PageReader(job)
        self.loading = False
        self.calculation_progress.hide()
        self.total_count = self.reader.summary(('', '', ''))[0]
        self._apply_filter()
        header = self.table.horizontalHeader()
        header.setMinimumSectionSize(70)
        for column, width in ((16, 104), (18, 122), (8, 94), (4, 124), (12, 124), (14, 132), (0, 98)):
            self.table.setColumnWidth(column, width)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)

    def _calculation_failed(self, error):
        job = self.sender()
        if job is None or job is not self.job:
            return
        self.loading = False
        self.calculation_progress.hide()
        self.table_note.setText("محاسبه اطلاعات انجام نشد؛ دوباره تلاش کنید.")
        QMessageBox.warning(self, "محاسبه اطلاعات", fa_text(error))

    def wait_for_data(self, timeout=30000):
        """Process events while awaiting initial data; used by diagnostics and UI tests."""
        from time import monotonic
        deadline = monotonic() + timeout / 1000
        while self.loading and monotonic() < deadline:
            loop = QEventLoop()
            QTimer.singleShot(10, loop.quit)
            loop.exec()
        if self.loading:
            raise TimeoutError("Calculation did not complete in time")

    @property
    def filters(self):
        return (self.search.text(), self.method_filter.currentData() or '',
                self.class_filter.currentData() or '')

    @property
    def page_count(self):
        return max(1, (self.matched_count + self.page_size - 1) // self.page_size)

    def _sort_page(self, column, order):
        self.sort_column = column
        self.sort_descending = order == Qt.SortOrder.DescendingOrder
        self.page_number = 0
        if self.reader:
            self._load_page()

    def _change_page_size(self, *_):
        self.page_size = self.page_sizes.currentData()
        self.go_page(0)

    def go_page(self, number):
        if self.loading or not self.reader:
            return
        self.page_number = min(max(0, number), self.page_count - 1)
        self._load_page()

    def _load_page(self):
        rows, values = self.reader.page(self.filters, self.sort_column, self.sort_descending,
                                        self.page_size, self.page_number * self.page_size)
        self.model.set_rows(rows, values)
        self.page_spin.blockSignals(True)
        self.page_spin.setRange(1, self.page_count)
        self.page_spin.setValue(self.page_number + 1)
        self.page_spin.blockSignals(False)
        self.pages_label.setText(f"از {fa_number(self.page_count)}")
        for button in (self.first_button, self.previous_button):
            button.setEnabled(self.page_number > 0)
        for button in (self.next_button, self.last_button):
            button.setEnabled(self.page_number < self.page_count - 1)
        first = self.page_number * self.page_size + 1 if self.matched_count else 0
        last = self.page_number * self.page_size + len(rows)
        self.table_note.setText(f"ردیف {fa_number(first)} تا {fa_number(last)} از {fa_number(self.matched_count)} نتیجه | کل دارایی‌ها: {fa_number(self.total_count)}")
        self.table_note.setText(self.table_note.text()+(' | سال بسته‌شده' if self.reader.period else ' | سال باز'))
        self.table_stack.setCurrentIndex(0 if rows else 1)
        self.empty_title.setText("دارایی مطابق جستجو پیدا نشد" if self.total_count else "هنوز دارایی ثبت نشده است")
        self.empty_hint.setText("عبارت جستجو یا فیلتر را تغییر دهید." if self.total_count else "اطلاعات دارایی را ثبت یا وارد کنید.")
        self._update_selection()

    def _apply_filter(self, *_):
        if self.loading or not self.reader:
            return
        self.page_number = 0
        self.matched_count, cost, depreciation = self.reader.summary(self.filters)
        self.count_card.value.setText(fa_number(self.matched_count))
        self.count_card.set_chip("")
        self.cost_card.value.setText(fa_number(cost, decimals=0, grouped=True))
        self.cost_card.set_chip("")
        self.dep_card.value.setText(fa_number(depreciation, decimals=0, grouped=True))
        self.dep_card.note.setText(f"سال مالی {fa_number(self.year.value())}")
        ratio = (depreciation / cost) if cost else 0
        self.dep_card.set_chip(f"{fa_number(ratio * 100, decimals=0)}٪ از بهای تمام‌شده", "accent")
        self.dep_card.set_progress(ratio)
        if self.year.value()==1404:
            self.dep_card.value.setText('—')
            self.dep_card.note.setText('فایل افتتاحیه فقط ذخیره انباشته پایان ۱۴۰۴ را دارد')
            self.dep_card.set_chip("", "muted")
            self.dep_card.set_progress(None)
        self.statusBar().showMessage("جمع مبالغ مربوط به همه نتایج جستجو است؛ گزارش و خروجی نیز همه صفحات را شامل می‌شود.")
        self._load_page()

    def report_values(self, scope='filtered', limit=None, exclude_fully_depreciated=False):
        if self.loading or not self.reader:
            raise ValueError("محاسبه اطلاعات در حال انجام است؛ پس از پایان دوباره اقدام کنید.")
        if scope == 'selected':
            values = [self.model._cache[i] for i in self._selected_rows()]
            if exclude_fully_depreciated:
                values = [row for row in values if not fully_depreciated_at_opening(row)]
            return iter(values if limit is None else values[:limit])
        filters = ('', '', '') if scope == 'all' else self.filters
        return (tuple(row[f'c{i}'] for i in range(len(HEADERS))) for row in
                self.reader.values(filters, self.sort_column, self.sort_descending, limit,
                                   exclude_fully_depreciated=exclude_fully_depreciated))

    def report_count(self, scope='filtered', exclude_fully_depreciated=False):
        if exclude_fully_depreciated:
            if scope == 'selected':
                return sum(1 for _ in self.report_values(scope, exclude_fully_depreciated=True))
            filters = ('', '', '') if scope == 'all' else self.filters
            return self.reader.summary(filters, exclude_fully_depreciated=True)[0]
        if scope == 'selected':
            return len(self._selected_rows())
        return self.total_count if scope == 'all' else self.matched_count

    def _update_selection(self, *_):
        count = len(self._selected_rows())
        closed = bool(self.reader and self.reader.period)
        self.asset_hint.setText('این سال بسته شده است؛ برای مشاهده جزئیات دارایی، «هزینه‌ها و تحویل» را باز کنید. تغییر شرایط فقط در سال باز مجاز است.'
                               if closed else 'برای ویرایش دوبار کلیک کنید؛ برای هزینه تکمیلی یا انتقال، دارایی را انتخاب و «هزینه‌ها و تحویل» را باز کنید.')
        self.edit_button.setEnabled(count == 1 and not closed)
        self.details_button.setEnabled(count == 1)
        self.delete_button.setEnabled(count > 0 and not closed)

    def _update_organization_header(self):
        org = self.db.get_organization()
        self.org_name.setText(fa_text(org.name) if org.name else "مدیریت اموال و محاسبه استهلاک سال مالی")
        self.org_avatar.clear()
        if org.logo:
            pixmap = QPixmap()
            if pixmap.loadFromData(org.logo):
                self.org_avatar.setPixmap(pixmap.scaled(50, 50, Qt.AspectRatioMode.KeepAspectRatio,
                                                        Qt.TransformationMode.SmoothTransformation))
        if self.org_avatar.pixmap() is None or self.org_avatar.pixmap().isNull():
            self.org_avatar.setText(org.name[:1] if org.name else "ا")

    def _selected_rows(self) -> list[int]:
        return sorted({self.proxy.mapToSource(i).row() for i in self.table.selectionModel().selectedRows()})

    # ---------- عملیات ----------
    def edit_organization(self) -> None:
        if not self._ensure_session():
            return
        dialog = OrganizationDialog(self.db, self)
        fit_to_screen(dialog)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._update_organization_header()

    def open_health(self) -> None:
        from ui.health_dialog import HealthDialog
        dialog = HealthDialog(self)
        fit_to_screen(dialog)
        dialog.exec()

    def open_report(self) -> None:
        if not self._ensure_session():
            return
        if self.loading:
            QMessageBox.information(self, "گزارش", "محاسبات در حال انجام است؛ پس از پایان دوباره اقدام کنید.")
            return
        if not self.total_count:
            QMessageBox.information(self, "گزارش", "ابتدا اطلاعات دارایی‌ها را ثبت یا وارد کنید.")
            return
        dialog = ReportDialog(self)
        fit_to_screen(dialog)
        dialog.exec()

    def add_asset(self) -> None:
        if not self._ensure_session():
            return
        dlg = AssetDialog(self)
        fit_to_screen(dlg)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            self.db.add_asset(dlg.asset)
        except (ValueError, DuplicateAssetError) as e:
            QMessageBox.warning(self, "ثبت دارایی", fa_text(e))
            return
        self.refresh()

    def edit_asset(self) -> None:
        if not self._ensure_session():
            return
        if self.reader and self.reader.period:
            QMessageBox.information(self,'سال بسته‌شده','برای ویرایش شرایط سال باز، ابتدا سال باز را انتخاب کنید.')
            return
        rows = self._selected_rows()
        if len(rows) != 1:
            QMessageBox.information(self, "ویرایش", "فقط یک ردیف را انتخاب کنید.")
            return
        dlg = AssetDialog(self, self.model.rows[rows[0]][0])
        fit_to_screen(dlg)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            try:
                self.db.update_asset(dlg.asset)
            except (ValueError, DuplicateAssetError) as error:
                QMessageBox.warning(self, "ذخیره دارایی", fa_text(error))
                return
            self.refresh()

    def open_asset_details(self):
        if not self._ensure_session():
            return
        rows = self._selected_rows()
        if len(rows) != 1:
            return
        dialog = AssetDetailsDialog(self, self.model.rows[rows[0]][0].asset_code)
        fit_to_screen(dialog)
        dialog.exec()

    def delete_assets(self) -> None:
        if not self._ensure_session():
            return
        rows = self._selected_rows()
        if not rows:
            QMessageBox.information(self, "حذف", "ردیفی انتخاب نشده است.")
            return
        codes = [self.model.rows[r][0].asset_code for r in rows]
        answer = QMessageBox.question(self, "تأیید حذف", f"{fa_number(len(codes))} دارایی حذف شود؟ این کار قابل بازگشت نیست.")
        if answer == QMessageBox.StandardButton.Yes:
            try:
                self.db.delete_assets(codes)
            except ValueError as error:
                QMessageBox.warning(self,'حذف دارایی',fa_text(error))
                return
            self.refresh()

    def import_file(self) -> None:
        if not self._ensure_session():
            return
        path, _ = QFileDialog.getOpenFileName(self, "انتخاب فایل اطلاعات", "", "اکسل / سی‌اس‌وی (*.xlsx *.xlsm *.csv)")
        if not path:
            return
        try:
            def existing_lookup(account):
                return io_service.find_accounting_asset(self.db, account)

            rows = io_service.accounting_preview(path, existing_lookup)
            choices = None
            if rows:
                from ui.accounting_import_dialog import AccountingImportDialog
                dialog = AccountingImportDialog(rows, self)
                if dialog.exec() != QDialog.DialogCode.Accepted:
                    return
                choices = dialog.choices()
            result = io_service.import_assets(path, existing_lookup=existing_lookup,
                                               accounting_choices=choices)
        except Exception as e:  # noqa: BLE001 — پیام را به کاربر نشان می‌دهیم
            QMessageBox.critical(self, "خطا در خواندن فایل", fa_text(e))
            return
        if not result.row_payloads and not result.cost_payloads:
            QMessageBox.information(self, 'ورود اطلاعات', 'فایل خالی است؛ هیچ ردیفی ثبت نشد.')
            return

        duplicates = [a.asset_code for a in result.assets if self.db.exists(a.asset_code)]
        overwrite = False
        if duplicates:
            ask = QMessageBox(QMessageBox.Icon.Question, "کد تکراری",
                              f"{fa_number(len(duplicates))} کد اموال از قبل در بانک وجود دارد. چه شود؟", parent=self)
            b_over = ask.addButton("به‌روزرسانی موجودها", QMessageBox.ButtonRole.ActionRole)
            ask.addButton("رد کردن تکراری‌ها", QMessageBox.ButtonRole.ActionRole)
            b_cancel = ask.addButton("انصراف", QMessageBox.ButtonRole.RejectRole)
            ask.exec()
            if ask.clickedButton() is b_cancel or ask.clickedButton() is None:
                return
            overwrite = ask.clickedButton() is b_over

        try:
            from services.import_drafts import ImportDraftService
            drafts = ImportDraftService(self.db, self.auth)
            counts = drafts.upload(result, overwrite)
        except Exception as error:
            QMessageBox.warning(self, "ورود اطلاعات", fa_text(f"ورود انجام نشد؛ تغییرات این ورود برگشت داده شد.\n{error}"))
            return
        self.refresh()
        errors = drafts.issues(result.source_digest)
        summary = (f"ثبت در اموال: {counts['inserted']}\nبه‌روزشده: {counts['updated']}\n"
                   f"ردشده (تکراری): {counts['skipped']}\nذخیره‌شده در نواقص ورود: {counts['pending']}")
        if errors:
            from ui.import_issues_dialog import ImportIssuesDialog
            dialog = ImportIssuesDialog(summary, errors, self, review_available=True)
            dialog.exec()
            if dialog.review_requested:
                self.open_import_drafts()
            return
        msg = QMessageBox(QMessageBox.Icon.Information, "نتیجه ورود اطلاعات",
                          fa_text(summary),
                          parent=self)
        msg.exec()

    def open_import_drafts(self):
        if not self._ensure_session():
            return
        from services.import_drafts import ImportDraftService
        from ui.import_drafts_dialog import ImportDraftsDialog
        ImportDraftsDialog(ImportDraftService(self.db, self.auth), self).exec()
        self.refresh()

    def export_file(self) -> None:
        if not self._ensure_session():
            return
        if self.loading or self.matched_count == 0:
            QMessageBox.information(self, "خروجی", "داده‌ای برای خروجی وجود ندارد.")
            return
        year = self.year.value()
        path, _ = QFileDialog.getSaveFileName(self, "ذخیره فایل اکسل", f"استهلاک_{fa_number(year)}.xlsx",
                                              "اکسل (*.xlsx)")
        if not path:
            return
        try:
            from services.report_service import Report, export_excel
            report = Report("گزارش دارایی و استهلاک", year,
                            [name for name, _ in io_service.EXPORT_COLUMNS],
                            [kind for _, kind in io_service.EXPORT_COLUMNS],
                            list(self.report_values()), None,
                            "همه نتایج جستجو در تمام صفحات | "+self.fiscal_report_context())
            export_excel(path, report)
        except Exception as e:  # noqa: BLE001
            QMessageBox.critical(self, "خطا در ذخیره فایل", fa_text(f"{e}\n(اگر فایل در اکسل باز است آن را ببندید.)"))
            return
        self.statusBar().showMessage(f"ذخیره شد: {path}", 8000)

    def export_sample(self) -> None:
        if not self._ensure_session():
            return
        path, _ = QFileDialog.getSaveFileName(self, "ذخیره قالب خالی", "قالب_ورود_اموال.xlsx", "اکسل (*.xlsx)")
        if path:
            try:
                io_service.export_template(path)
            except Exception as e:  # noqa: BLE001
                QMessageBox.critical(self, "خطا", fa_text(e))
