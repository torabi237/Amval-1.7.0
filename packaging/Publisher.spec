# Single publisher executable. Private key remains an external DPAPI file.
from pathlib import Path
from PyQt6.QtCore import QLibraryInfo
root = Path(SPECPATH).parent
qt_bins = Path(QLibraryInfo.path(QLibraryInfo.LibraryPath.BinariesPath))
qt_translations = Path(QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath))
datas = [(str(root / "assets/fonts"), "assets/fonts"),
         (str(root / "assets/amval.ico"), "assets"),
         (str(root / "assets/licenses"), "assets/licenses"),
         (str(qt_translations / "qtbase_fa.qm"), "PyQt6/Qt6/translations")]
binaries = [(str(path), "PyQt6/Qt6/bin") for path in qt_bins.glob("*140*.dll")]
a = Analysis([str(root / "publisher_main.py")], pathex=[str(root)], binaries=binaries,
             datas=datas, hiddenimports=[],
             excludes=["pandas", "numpy", "openpyxl", "PIL", "tkinter", "matplotlib", "IPython", "pytest",
                       "database", "services.backup_service", "services.restore_service", "ui.main_window",
                       "PyQt6.QtWebEngineCore", "PyQt6.QtWebEngineWidgets", "PyQt6.QtPrintSupport"],
             noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name="Amval-License-Manager", debug=False,
          bootloader_ignore_signals=False, strip=False, upx=False, console=False,
          icon=str(root / "assets/amval.ico"), version=str(root / "packaging/publisher_version_info.txt"))
