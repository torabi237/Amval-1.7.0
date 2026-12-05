"""بارگذاری قلم Nazanin موجود در سیستم یا پوشه قلم‌های برنامه."""
import os
from pathlib import Path

from PyQt6.QtGui import QFont, QFontDatabase

from core.presentation import FONT_FAMILY
from core.paths import resource_path

_loaded = False
_family = FONT_FAMILY


def font_family() -> str:
    global _loaded, _family
    if not _loaded:
        windows_fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
        bundled_fonts = resource_path("assets/fonts")
        for root in (bundled_fonts, windows_fonts):
            # قلم جایگزین فقط برای نویسه‌های غایب Nazanin، مانند نشانی ایمیل و جداکننده‌ها.
            for name in ("B Nazanin-.ttf", "B Nazanin Bold-.ttf", "Nazanin.ttf", "Nazaninb.ttf",
                         "tahoma.ttf", "tahomabd.ttf"):
                path = root / name
                if path.is_file():
                    QFontDatabase.addApplicationFont(str(path))
        families = QFontDatabase.families()
        _family = next((name for name in (FONT_FAMILY, "Nazanin", "IRNazanin") if name in families), FONT_FAMILY)
        _loaded = True
    return _family


def app_font(size=13, bold=False) -> QFont:
    font = QFont(font_family(), size)
    font.setBold(bold)
    return font
