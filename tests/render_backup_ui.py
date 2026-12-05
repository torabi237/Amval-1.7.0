"""تصویر فرم بک‌آپ با بانک و فایل‌های موقت مستقل."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import sys
import tempfile
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PyQt6.QtWidgets import QApplication
from core.depreciation import Asset
from database.db_manager import DatabaseManager
from services.backup_service import BackupService
from ui.backup_dialog import BackupDialog
from ui.theme import apply_theme


def main():
    app = QApplication([])
    apply_theme(app)
    with tempfile.TemporaryDirectory() as temporary:
        db = DatabaseManager(Path(temporary) / "assets.db")
        db.add_asset(Asset("001", "رایانه", "1402/01/01", "1402/01/01", 120000000, useful_life=5))
        backup = BackupService(db)
        backup.create_auto_backup()
        backup.create_auto_backup()
        dialog = BackupDialog(backup)
        dialog.show()
        app.processEvents()
        dialog.grab().save(str(Path(__file__).resolve().parent / "_backup_preview.png"))
        dialog.close()
        db.close()


if __name__ == "__main__":
    main()
