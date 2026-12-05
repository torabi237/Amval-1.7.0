"""ظاهر یکپارچه برنامه، زبان فارسی و ترجمه کنترل‌های استاندارد Qt."""
from PyQt6.QtCore import QLibraryInfo, QLocale, Qt, QTranslator

from core.fonts import app_font, font_family

STYLE = """
QWidget { color: #14243b; }
QMainWindow, QDialog { background: #f1f5fa; }
QWidget#Workspace { background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #e6edf5, stop:1 #dde6f1); }
QFrame#Sheet { background: #f5f9fd; border: 1px solid #e4ecf4; border-radius: 20px; }
QFrame#StatusStrip { background: #ffffff; border: 1px solid #e4ecf4; border-radius: 13px; }
QFrame#StatusStrip QLabel#Hint { color: #7d90a6; }
QDialog QLabel#PageTitle { font-size: 19pt; }

/* ---------- نوار کناری ---------- */
QFrame#Sidebar {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #102437, stop:0.62 #0d2033, stop:1 #0b1b2b);
    border: none; border-radius: 20px;
}
QFrame#Sidebar QLabel { color: #b9cddf; background: transparent; }
QLabel#BrandMark {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #17a2b2, stop:1 #0d6b7a);
    border-radius: 14px;
}
QLabel#BrandTitle { font-size: 18pt; font-weight: bold; color: #ffffff; }
QLabel#BrandSubtitle { color: #8ea9c2; font-size: 10pt; }
QLabel#SidebarSection { color: #7d97b1; font-size: 9.5pt; padding: 12px 6px 2px; }
QFrame#SidebarRule { background: rgba(255, 255, 255, 0.10); border: none; }
QFrame#Sidebar QToolButton {
    background: transparent; border: 1px solid transparent; border-radius: 12px;
    color: #b9cddf; padding: 0; min-width: 56px; min-height: 52px;
}
QFrame#Sidebar QToolButton:hover { background: rgba(255, 255, 255, 0.08); color: #ffffff; }
QFrame#Sidebar QToolButton[active="true"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 rgba(23, 162, 178, 0.34), stop:1 rgba(23, 162, 178, 0.12));
    border: 1px solid rgba(96, 216, 226, 0.28);
}
QLabel#SidebarFooter { color: #8ea9c2; font-size: 9.5pt; }
QLabel#SidebarVersion {
    color: #a9c2d7; background: rgba(255, 255, 255, 0.06);
    border-radius: 8px; padding: 3px 8px; font-size: 9.5pt;
}

/* ---------- سربرگ و شاخص‌ها ---------- */
QLabel#PageTitle { font-size: 22pt; font-weight: bold; color: #14243b; }
QLabel#SectionTitle { font-size: 14.5pt; font-weight: bold; color: #14243b; }
QLabel#Muted, QLabel#Hint { color: #7086a0; }
QLabel#Error { color: #b94c5a; padding: 4px 0; }
QLabel#SetupNotice { background: #eaf4f6; color: #145f6b; border-radius: 10px; padding: 12px; }
QLabel#DateBadge {
    background: #ffffff; color: #3d5169; border: 1px solid #e4ecf4;
    border-radius: 11px; padding: 9px 14px;
}
QLabel#YearBadge {
    background: #eaf2f8; color: #4b6480; border: 1px solid #dbe7f1;
    border-radius: 11px; padding: 9px 14px;
}
QLabel#Avatar {
    background: #e4f3f5; color: #0a6270; border: 1px solid #cfe8ec;
    border-radius: 15px; font-size: 20pt; font-weight: bold;
}

QFrame#Card, QWidget#Card { background: #ffffff; border: 1px solid #e4ecf4; border-radius: 16px; }
QFrame#Card[accent="true"] { border-right: 4px solid #0d7d8c; }
QLabel#MetricUnit { color: #8a9cb0; font-size: 10.5pt; }
QProgressBar#MetricProgress { background: #e9f0f6; border: none; border-radius: 3px; }
QProgressBar#MetricProgress::chunk { background: #0d7d8c; border-radius: 3px; }
QFrame#Card QLabel, QWidget#Card QLabel { background: transparent; border: none; }
QFrame#Card QLabel#SetupNotice, QWidget#Card QLabel#SetupNotice {
    background: #eaf4f6; color: #145f6b; border-radius: 10px; padding: 12px;
}
QFrame#Card QLabel#MetricChip, QWidget#Card QLabel#MetricChip {
    background: #e3f6ee; color: #16805f; border-radius: 9px; padding: 2px 9px;
}
QFrame#Card QLabel#Error, QWidget#Card QLabel#Error { color: #b94c5a; }
QLabel#MetricTitle { color: #7086a0; font-size: 11pt; }
QLabel#MetricValue { font-size: 21pt; font-weight: bold; color: #14243b; }
QLabel#MetricValue[accent="true"] { color: #0a6270; }
QLabel#MetricNote { color: #8a9cb0; font-size: 9.5pt; }
QLabel#MetricTile { background: #eef4f9; border-radius: 11px; }
QLabel#MetricTile[accent="true"] { background: #e4f3f5; }
QLabel#MetricChip {
    background: #e3f6ee; color: #16805f; border-radius: 9px;
    padding: 2px 9px; font-size: 9.5pt;
}
QLabel#MetricChip[tone="muted"] { background: #eef4f9; color: #5f7590; }
QLabel#MetricChip[tone="accent"] { background: #e4f3f5; color: #0a6270; }
QLabel#MetricChip[tone="warn"] { background: #fff3e2; color: #a46812; }
QFrame#MetricBar { background: #e4ecf4; border: none; border-radius: 2px; }
QFrame#MetricBar[accent="true"] { background: #0d7d8c; }

/* ---------- پنجره‌های گفتگو ---------- */
QLabel#HeaderTile {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #17a2b2, stop:1 #0b6573);
    border-radius: 13px;
}
QLabel#PageSubtitle { color: #7086a0; font-size: 11.5pt; }
QFrame#SectionCard { background: #ffffff; border: 1px solid #e4ecf4; border-radius: 14px; }
QFrame#SectionCard QLabel { background: transparent; border: none; }
QLabel#SectionTile { background: #e4f3f5; border-radius: 9px; }
QFrame#SectionBar { background: #0d7d8c; border: none; border-radius: 2px; }
QLabel#SectionHint { color: #7d90a6; font-size: 10.5pt; }
QLabel#FieldLabel { color: #5f7590; font-size: 10.5pt; }
QFrame#DialogFooter { background: #ffffff; border: 1px solid #e4ecf4; border-radius: 14px; }
QFrame#SectionCard QLabel#SectionTitle { font-size: 13pt; color: #14243b; }

/* ---------- دکمه‌ها ---------- */
QPushButton {
    background: #ffffff; border: 1px solid #d3e0ec; border-radius: 10px;
    padding: 6px 14px; min-height: 24px; color: #3d5169;
}
QPushButton:hover { background: #f4f8fb; border-color: #b9cddf; }
QPushButton:pressed { background: #e9f1f7; }
QPushButton[role="primary"] {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #11899a, stop:1 #0d7381);
    color: #ffffff; border-color: #0c6b79; font-weight: bold;
}
QPushButton[role="primary"]:hover { background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #0f93a5, stop:1 #0b6b78); }
QPushButton[role="soft"] { background: #e4f3f5; border-color: #cfe8ec; color: #0a6270; }
QPushButton[role="soft"]:hover { background: #d7edf0; border-color: #b9dde3; }
QPushButton[role="danger"] { color: #c14a5c; background: #fff7f8; border-color: #f0dce0; }
QPushButton[role="danger"]:hover { background: #fbe7eb; }
QPushButton[role="ghost"] { background: transparent; border-color: transparent; color: #7d90a6; }
QPushButton[role="ghost"]:hover { background: #eef4f9; }
QPushButton[role="pager"] {
    background: #f5f8fb; border-color: transparent; color: #5f7590;
    min-width: 26px; padding: 4px 9px; border-radius: 12px; font-weight: bold;
}
QPushButton[role="pager"]:hover { background: #e9f1f8; color: #14243b; }
QPushButton[role="pager"]:disabled { background: #f8fbfd; color: #becbd8; }
QComboBox[role="filter"] {
    background: #f5f8fb; border: 1px solid transparent; border-radius: 11px; padding: 7px 12px;
}
QComboBox[role="filter"]:hover { background: #eef4f9; }
QComboBox[role="filter"]:focus { border: 1px solid #8cbfc8; }
QToolButton#AccountChip {
    background: #ffffff; border: 1px solid #e4ecf4; border-radius: 14px;
    padding: 6px 14px; color: #3d5169;
}
QToolButton#AccountChip:hover { background: #f4f8fb; border-color: #cfe0ec; }
QPushButton:disabled { color: #a4afbc; background: #f0f3f6; border-color: #e4e9ef; }
QPushButton:focus { border: 2px solid #8cbfc8; }
QToolButton { background: #ffffff; border: 1px solid #d3e0ec; border-radius: 10px; padding: 6px 12px; }
QToolButton:hover { background: #f4f8fb; border-color: #b9cddf; }

/* ---------- اعلان‌ها و منو ---------- */
QMenu { background: #ffffff; border: 1px solid #dce4ed; border-radius: 10px; padding: 6px; }
QMenu::item { padding: 8px 22px; border-radius: 6px; }
QMenu::item:selected { background: #e4f3f5; color: #0a6270; }
QMenu::separator { height: 1px; background: #e8eef5; margin: 5px 8px; }

/* ---------- فیلدها ---------- */
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QTextEdit {
    background: #ffffff; border: 1px solid #dce4ed; border-radius: 10px;
    padding: 6px 10px; min-height: 25px;
    selection-background-color: #0d7d8c; selection-color: #ffffff;
}
QLineEdit:focus, QTextEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus { border: 1px solid #0d7d8c; }
QLineEdit:read-only { background: #f7fafc; color: #7086a0; }
QComboBox { padding-right: 12px; }
QComboBox::drop-down { width: 22px; border: none; }
QComboBox QAbstractItemView {
    background: #ffffff; selection-background-color: #e4f3f5; selection-color: #14243b;
    border: 1px solid #dce4ed; border-radius: 8px; padding: 5px;
}
QCheckBox { spacing: 9px; }
QCheckBox::indicator, QListWidget::indicator { width: 17px; height: 17px; }

/* ---------- جدول‌ها ---------- */
QTableView, QTableWidget {
    background: #ffffff; alternate-background-color: #f8fbfd; border: none;
    gridline-color: #eef3f8; selection-background-color: #e4f3f5; selection-color: #0a4f59;
}
/* رنگ پس‌زمینه ردیف‌ها (هشدار/خطا) با data role رنگ می‌شود؛ قاعده ::item آن را می‌پوشاند. */
QTableView::item:selected, QTableWidget::item:selected { background: #e4f3f5; color: #0a4f59; }
QHeaderView::section {
    background: #fbfdff; color: #8496ab; border: none; border-bottom: 1px solid #edf2f8;
    padding: 9px 6px; font-weight: normal; font-size: 9.5pt;
}
QTableCornerButton::section { background: #f7fafc; border: none; }
QListWidget { border: 1px solid #e4ecf4; border-radius: 10px; background: #ffffff; outline: none; }
QListWidget::item { padding: 6px 10px; }
QListWidget::item:selected { background: #e4f3f5; color: #0a6270; }

/* ---------- تب و گروه ---------- */
QTabWidget::pane { border: 1px solid #e4ecf4; border-radius: 12px; background: #ffffff; top: -1px; }
QTabBar::tab {
    background: transparent; color: #7086a0; padding: 9px 18px; margin-left: 4px;
    border: 1px solid transparent; border-top-left-radius: 10px; border-top-right-radius: 10px;
}
QTabBar::tab:selected { background: #ffffff; color: #0a6270; border-color: #e4ecf4; border-bottom-color: #ffffff; }
QTabBar::tab:hover { color: #14243b; }
QGroupBox { border: 1px solid #e4ecf4; border-radius: 12px; margin-top: 14px; padding-top: 10px; }
QGroupBox::title { subcontrol-origin: margin; right: 14px; padding: 0 6px; color: #5f7590; }

QLabel#FilterLink { color: #7d90a6; padding: 4px; }
QLabel#FilterLink:hover { color: #0a6270; }

/* ---------- اسکرول و وضعیت ---------- */
QScrollArea { border: none; background: transparent; }
QScrollArea > QWidget > QWidget { background: transparent; }
QFrame#Card QScrollArea > QWidget > QWidget { background: #ffffff; }
QScrollBar:vertical { background: #eef3f8; width: 10px; margin: 0; border-radius: 5px; }
QScrollBar::handle:vertical { background: #c5d0dc; min-height: 30px; border-radius: 5px; }
QScrollBar::handle:vertical:hover { background: #aebccb; }
QScrollBar:horizontal { background: #eef3f8; height: 10px; margin: 0; border-radius: 5px; }
QScrollBar::handle:horizontal { background: #c5d0dc; min-width: 30px; border-radius: 5px; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QStatusBar { color: #7086a0; background: #f1f5fa; border: none; padding: 4px 14px; }
QStatusBar::item { border: none; }
QSplitter::handle { background: #e4ecf4; }
QToolTip { background: #102437; color: #ffffff; border: none; padding: 6px; border-radius: 6px; }
QProgressBar { background: #e9f0f6; border: none; border-radius: 3px; }
QProgressBar::chunk { background: #0d7d8c; border-radius: 3px; }
"""


def apply_theme(app):
    QLocale.setDefault(QLocale(QLocale.Language.Persian, QLocale.Country.Iran))
    app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
    app.setStyle("Fusion")
    app.setFont(app_font())
    app.setStyleSheet(f'QWidget {{ font-family: "{font_family()}"; font-size: 12.5pt; }}\n' + STYLE)
    translator = QTranslator(app)
    translator.load("qtbase_fa", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath))
    app.installTranslator(translator)
    app._persian_translator = translator
