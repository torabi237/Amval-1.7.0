"""Preview release forms with temporary data and a fictitious device code."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import sys
import tempfile
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from PyQt6.QtWidgets import QApplication
from database.db_manager import DatabaseManager
from services.backup_service import BackupService
from services.license_service import LicenseService
from ui.backup_dialog import BackupDialog
from ui.license_dialog import LicenseDialog
from ui.update_dialog import UpdateDialog
from ui.theme import apply_theme

app = QApplication([])
apply_theme(app)
with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)
    db = DatabaseManager(root / "assets.db")
    backup = BackupService(db)
    backup.create_auto_backup()
    license_service = LicenseService(True, root / "licensing", fingerprint="AB" * 32)
    dialogs = [(BackupDialog(backup), "restore"), (LicenseDialog(license_service, mandatory=True), "activation"),
               (UpdateDialog(), "updates")]
    for dialog, name in dialogs:
        dialog.show()
        app.processEvents()
        dialog.grab().save(str(ROOT / ".build_tools" / f"{name}-preview.png"))
        dialog.close()
    db.close()
