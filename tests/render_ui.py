"""تصویر بررسی رابط با اطلاعات نمونه؛ بدون استفاده از بانک واقعی."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PyQt6.QtWidgets import QApplication
from core.depreciation import Asset
from database.db_manager import DatabaseManager
from services.organization import Organization
from ui.main_window import AssetDialog, MainWindow
from ui.organization_dialog import OrganizationDialog
from ui.report_dialog import ReportDialog
from ui.theme import apply_theme


def main():
    root = Path(__file__).resolve().parent.parent
    app = QApplication([])
    apply_theme(app)
    db = DatabaseManager(":memory:")
    db.save_organization(Organization(name="شرکت توسعه و سرمایه‌گذاری پارس", economic_code="411123456789",
        national_id="10101234567", phone="02112345678", mobile="09121234567",
        email="info@example.com", address="تهران، خیابان ولیعصر، ساختمان مرکزی", postal_code="1234567890"))
    for code, title, cost, method, life, rate, prior in (
        ("1001", "رایانه واحد حسابداری", 120000000, "SL", 5, 0, 40000000),
        ("1002", "خودروی سواری شرکت", 3500000000, "DB", 0, 25, 500000000),
        ("1003", "تجهیزات دفتر مرکزی", 850000000, "SL", 10, 0, 120000000),
        ("1004", "سرور و تجهیزات شبکه", 980000000, "SL", 5, 0, 250000000),
        ("1005", "ماشین‌آلات کارگاه", 5600000000, "DB", 0, 15, 900000000),
    ):
        db.add_asset(Asset(code, title, "1402/05/15", "1402/05/15", cost,
                           prior_depreciation=prior, method=method, useful_life=life, rate=rate))
    window = MainWindow(db)
    window.wait_for_data()
    window.show()
    app.processEvents()
    window.grab().save(str(root / "ui_preview.png"))
    window.resize(1120, 740)
    app.processEvents()
    window.grab().save(str(root / "tests" / "_compact_preview.png"))
    for dialog, filename in ((AssetDialog(window, db.get_asset("1001")), "_asset_preview.png"),
                             (OrganizationDialog(db, window), "_organization_preview.png"),
                             (ReportDialog(window), "_report_preview.png")):
        dialog.show()
        app.processEvents()
        dialog.grab().save(str(root / "tests" / filename))
        dialog.close()
    window.close()
    db.close()


if __name__ == "__main__":
    main()
