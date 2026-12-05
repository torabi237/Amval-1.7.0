# PyInstaller build: resources are allowlisted; user databases are never included.
from pathlib import Path
from PyQt6.QtCore import QLibraryInfo

root = Path(SPECPATH).parent
qt_bins = Path(QLibraryInfo.path(QLibraryInfo.LibraryPath.BinariesPath))
qt_translations = Path(QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath))
datas = [(str(root / "assets"), "assets"),
         (str(root / "assets_template.xlsx"), "."),
         (str(qt_translations / "qtbase_fa.qm"), "PyQt6/Qt6/translations")]
for name in ("AUTH_GUIDE.md", "BACKUP_GUIDE.md", "REPORTS_GUIDE.md", "INSTALL_GUIDE.md", "UPDATES_GUIDE.md", "ACTIVATION_GUIDE.md", "ASSETS_GUIDE.md", "FISCAL_YEARS_GUIDE.md"):
    datas.append((str(root / name), "."))
# App-local Microsoft runtimes shipped with Qt; no system-wide runtime install.
binaries = [(str(path), "PyQt6/Qt6/bin") for path in qt_bins.glob("*140*.dll")]
a = Analysis([str(root / "main.py")], pathex=[str(root)], binaries=binaries,
             datas=datas, hiddenimports=["PyQt6.QtSvg"],
             excludes=["publisher_tools", "publisher_main", "tkinter", "matplotlib", "IPython", "pytest", "PyQt6.QtWebEngineCore", "PyQt6.QtWebEngineWidgets"],
             noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="Amval", debug=False,
          bootloader_ignore_signals=False, strip=False, upx=False, console=False,
          icon=str(root / "assets/amval.ico"), version=str(root / "packaging/version_info.txt"))
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="Amval")
