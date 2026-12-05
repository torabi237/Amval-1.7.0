"""اجزای مشترک رابط فارسی."""
from PyQt6.QtCore import QLocale, QSize, Qt
from PyQt6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import (
    QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QProgressBar, QPushButton,
    QSizePolicy, QToolButton, QVBoxLayout, QWidget,
)

from core.presentation import fa_text


def persian_locale():
    return QLocale(QLocale.Language.Persian, QLocale.Country.Iran)


class PersianLineEdit(QLineEdit):
    def __init__(self, text="", parent=None):
        super().__init__(parent)
        self.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute)
        self.textEdited.connect(self._localize)
        self.setText(text)

    def setText(self, text):
        super().setText(fa_text(text))

    def _localize(self, text):
        position = self.cursorPosition()
        localized = fa_text(text)
        if localized != text:
            super().setText(localized)
            self.setCursorPosition(position)


class PersianFileDialog(QFileDialog):
    @staticmethod
    def getExistingDirectory(parent=None, caption="", directory="", options=QFileDialog.Option.ShowDirsOnly):
        return QFileDialog.getExistingDirectory(parent, caption, directory,
                                                options | QFileDialog.Option.DontUseNativeDialog)

    @staticmethod
    def getOpenFileName(parent=None, caption="", directory="", filter="", initialFilter="", options=QFileDialog.Option(0)):
        return QFileDialog.getOpenFileName(parent, caption, directory, filter, initialFilter,
                                          options | QFileDialog.Option.DontUseNativeDialog)

    @staticmethod
    def getSaveFileName(parent=None, caption="", directory="", filter="", initialFilter="", options=QFileDialog.Option(0)):
        return QFileDialog.getSaveFileName(parent, caption, directory, filter, initialFilter,
                                          options | QFileDialog.Option.DontUseNativeDialog)


def icon(name, color="#6d8399") -> QIcon:
    pixmap = QPixmap(24, 24)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor(color), 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    if name == "grid":
        for x, y in ((4, 4), (14, 4), (4, 14), (14, 14)):
            painter.drawRoundedRect(x, y, 6, 6, 1, 1)
    elif name == "home":
        painter.drawLine(4, 11, 12, 4); painter.drawLine(12, 4, 20, 11)
        painter.drawLine(6, 10, 6, 20); painter.drawLine(18, 10, 18, 20)
        painter.drawLine(6, 20, 18, 20); painter.drawLine(10, 20, 10, 15); painter.drawLine(10, 15, 14, 15)
        painter.drawLine(14, 15, 14, 20)
    elif name == "trend":
        painter.drawLine(4, 18, 9, 12); painter.drawLine(9, 12, 13, 16); painter.drawLine(13, 16, 20, 7)
        painter.drawLine(15, 7, 20, 7); painter.drawLine(20, 7, 20, 12)
    elif name in ("report", "file"):
        painter.drawRoundedRect(5, 3, 14, 18, 2, 2)
        for y, end in ((8, 15), (12, 16), (16, 13)):
            painter.drawLine(8, y, end, y)
    elif name == "org":
        painter.drawRect(5, 5, 14, 16)
        for x in (8, 14):
            for y in (8, 12):
                painter.drawLine(x, y, x + 2, y)
        painter.drawRect(10, 16, 4, 5)
    elif name in ("import", "export"):
        painter.drawLine(4, 16, 4, 20); painter.drawLine(4, 20, 20, 20); painter.drawLine(20, 20, 20, 16)
        if name == "import":
            painter.drawLine(12, 3, 12, 15); painter.drawLine(7, 10, 12, 15); painter.drawLine(17, 10, 12, 15)
        else:
            painter.drawLine(12, 15, 12, 3); painter.drawLine(7, 8, 12, 3); painter.drawLine(17, 8, 12, 3)
    elif name == "plus":
        painter.drawLine(5, 12, 19, 12); painter.drawLine(12, 5, 12, 19)
    elif name == "edit":
        painter.drawLine(5, 18, 17, 6); painter.drawLine(8, 21, 20, 9)
        painter.drawLine(5, 18, 4, 22); painter.drawLine(4, 22, 8, 21); painter.drawLine(17, 6, 20, 9)
    elif name == "delete":
        painter.drawLine(4, 6, 20, 6); painter.drawLine(9, 3, 15, 3)
        painter.drawRoundedRect(6, 6, 12, 15, 2, 2)
        painter.drawLine(10, 10, 10, 17); painter.drawLine(14, 10, 14, 17)
    elif name == "check":
        painter.drawEllipse(4, 4, 16, 16)
        painter.drawLine(8, 12, 11, 15); painter.drawLine(11, 15, 16, 8)
    elif name == "search":
        painter.drawEllipse(4, 4, 12, 12); painter.drawLine(15, 15, 21, 21)
    elif name == "money":
        painter.drawRoundedRect(3, 6, 18, 13, 2, 2); painter.drawEllipse(9, 9, 6, 6)
    elif name == "calendar":
        painter.drawRoundedRect(4, 6, 16, 15, 2, 2); painter.drawLine(4, 11, 20, 11)
        painter.drawLine(8, 3, 8, 8); painter.drawLine(16, 3, 16, 8)
    elif name == "refresh":
        painter.drawArc(5, 5, 14, 14, 40 * 16, 280 * 16)
        painter.drawLine(18, 4, 18, 10); painter.drawLine(18, 10, 12, 10)
    elif name == "help":
        painter.drawEllipse(4, 4, 16, 16)
        painter.drawArc(9, 8, 7, 7, 30 * 16, 230 * 16); painter.drawLine(12, 15, 12, 17)
    elif name == "logo":
        painter.drawLine(4, 11, 12, 4); painter.drawLine(12, 4, 20, 11)
        painter.drawLine(6, 10, 6, 20); painter.drawLine(18, 10, 18, 20)
        painter.drawLine(5, 20, 19, 20); painter.drawRect(10, 14, 4, 6)
    painter.end()
    return QIcon(pixmap)


def action_button(text, slot, name=None, role=None):
    button = QPushButton(text)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    if name:
        button.setIcon(icon(name, "white" if role == "primary" else "#c25461" if role == "danger" else "#6d8399"))
        button.setIconSize(QSize(20, 20))
    if role:
        button.setProperty("role", role)
    button.clicked.connect(slot)
    return button


class MetricCard(QFrame):
    def __init__(self, title, note, name="money", accent=False, unit=None):
        super().__init__()
        self.setObjectName("Card")
        self.setProperty("accent", accent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 12, 18, 12)
        layout.setSpacing(4)
        top = QHBoxLayout()
        top.setSpacing(10)
        tile = QLabel()
        tile.setObjectName("MetricTile")
        tile.setProperty("accent", accent)
        tile.setFixedSize(34, 34)
        tile.setAlignment(Qt.AlignmentFlag.AlignCenter)
        tile.setPixmap(icon(name, "#0a6270" if accent else "#5c7893").pixmap(20, 20))
        top.addWidget(tile)
        label = QLabel(title)
        label.setObjectName("MetricTitle")
        top.addWidget(label)
        top.addStretch()
        self.chip = QLabel()
        self.chip.setObjectName("MetricChip")
        self.chip.hide()
        top.addWidget(self.chip)
        layout.addLayout(top)
        layout.addSpacing(4)
        value_row = QHBoxLayout()
        value_row.setSpacing(6)
        self.value = QLabel("۰")
        self.value.setObjectName("MetricValue")
        self.value.setProperty("accent", accent)
        self.value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute)
        value_row.addWidget(self.value)
        self.unit = QLabel(unit or "")
        self.unit.setObjectName("MetricUnit")
        self.unit.setAlignment(Qt.AlignmentFlag.AlignBottom)
        self.unit.setVisible(bool(unit))
        value_row.addWidget(self.unit)
        value_row.addStretch()
        layout.addLayout(value_row)
        self.progress = QProgressBar()
        self.progress.setObjectName("MetricProgress")
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(6)
        self.progress.setRange(0, 1000)
        self.progress.hide()
        layout.addWidget(self.progress)
        self.note = QLabel(note)
        self.note.setObjectName("MetricNote")
        self.note.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute)
        self.note.setWordWrap(True)
        layout.addWidget(self.note)

    def set_chip(self, text, tone="ok"):
        self.chip.setText(text)
        self.chip.setProperty("tone", tone)
        self.chip.setVisible(bool(text))
        self.chip.style().unpolish(self.chip)
        self.chip.style().polish(self.chip)

    def set_progress(self, ratio):
        if ratio is None:
            self.progress.hide()
            return
        self.progress.setValue(int(max(0.0, min(1.0, ratio)) * 1000))
        self.progress.show()


class MetricDivider(QFrame):
    def __init__(self, accent=False):
        super().__init__()
        self.setObjectName("MetricBar")
        self.setProperty("accent", accent)
        self.setFixedWidth(3)


def rail_button(text, slot, name, active=False):
    """دکمه آیکونی نوار کناری؛ متن فقط در راهنمای شناور دیده می‌شود."""
    button = QToolButton()
    button.setToolTip(text)
    button.setAccessibleName(text)
    button.setIcon(icon(name, "#6fd9e2" if active else "#b9cddf"))
    button.setIconSize(QSize(23, 23))
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setProperty("active", active)
    button.clicked.connect(slot)
    return button


def page_header(title, subtitle="", name="logo"):
    """سربرگ یکسان پنجره‌ها: کاشی آیکون، عنوان و توضیح کوتاه."""
    header = QWidget()
    header.setObjectName("PageHeader")
    row = QHBoxLayout(header)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(14)
    tile = QLabel()
    tile.setObjectName("HeaderTile")
    tile.setFixedSize(48, 48)
    tile.setAlignment(Qt.AlignmentFlag.AlignCenter)
    tile.setPixmap(icon(name, "white").pixmap(27, 27))
    row.addWidget(tile)
    text = QVBoxLayout()
    text.setSpacing(2)
    heading = QLabel(title)
    heading.setObjectName("PageTitle")
    text.addWidget(heading)
    if subtitle:
        note = QLabel(subtitle)
        note.setObjectName("PageSubtitle")
        note.setWordWrap(True)
        text.addWidget(note)
    row.addLayout(text, 1)
    return header, heading


def section_card(title, hint="", name=None):
    """کارت بخش‌بندی‌شده با عنوان؛ چیدمان محتوا در layout برگشتی انجام می‌شود."""
    card = QFrame()
    card.setObjectName("SectionCard")
    layout = QVBoxLayout(card)
    layout.setContentsMargins(18, 15, 18, 18)
    layout.setSpacing(12)
    head = QHBoxLayout()
    head.setSpacing(9)
    if name:
        tile = QLabel()
        tile.setObjectName("SectionTile")
        tile.setFixedSize(30, 30)
        tile.setAlignment(Qt.AlignmentFlag.AlignCenter)
        tile.setPixmap(icon(name, "#0a6270").pixmap(18, 18))
        head.addWidget(tile)
    bar = QFrame()
    bar.setObjectName("SectionBar")
    bar.setFixedSize(4, 17)
    head.addWidget(bar)
    label = QLabel(title)
    label.setObjectName("SectionTitle")
    head.addWidget(label)
    head.addStretch()
    layout.addLayout(head)
    if hint:
        note = QLabel(hint)
        note.setObjectName("SectionHint")
        note.setWordWrap(True)
        layout.addWidget(note)
    return card, layout


def field_grid(pairs, columns=2):
    """فیلدها با برچسب بالای هر فیلد، در چند ستون (پیش‌فرض دو ستون)."""
    widget = QWidget()
    grid = QGridLayout(widget)
    grid.setContentsMargins(0, 0, 0, 0)
    grid.setHorizontalSpacing(16)
    grid.setVerticalSpacing(12)
    for index, (label, field) in enumerate(pairs):
        cell = QVBoxLayout()
        cell.setSpacing(5)
        caption = QLabel(label)
        caption.setObjectName("FieldLabel")
        cell.addWidget(caption)
        field.setSizePolicy(QSizePolicy.Policy.Expanding, field.sizePolicy().verticalPolicy())
        if field.minimumWidth() < 120:
            field.setMinimumWidth(120)
        cell.addWidget(field)
        grid.addLayout(cell, index // columns, index % columns)
    for column in range(columns):
        grid.setColumnStretch(column, 1)
    return widget


def dialog_footer(*buttons):
    """نوار پایین پنجره با دکمه‌های عملیات."""
    footer = QFrame()
    footer.setObjectName("DialogFooter")
    row = QHBoxLayout(footer)
    row.setContentsMargins(12, 10, 12, 10)
    row.setSpacing(8)
    row.addStretch()
    for button in buttons:
        row.addWidget(button)
    return footer


def fit_to_screen(window):
    screen = window.screen()
    if screen:
        available = screen.availableGeometry()
        window.resize(min(window.width(), available.width() - 32),
                      min(window.height(), available.height() - 48))
