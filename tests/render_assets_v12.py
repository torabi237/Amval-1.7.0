"""رندر رابط جدید با بانک موقت برای بررسی بصری."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from PyQt6.QtWidgets import QApplication
from core.depreciation import Asset, CostEntry
from database.db_manager import DatabaseManager
from services.organization import Organization
from ui.main_window import MainWindow
from ui.asset_dialogs import AssetDialog, AssetDetailsDialog, CustodyDialog
from ui.theme import apply_theme

app = QApplication([])
apply_theme(app)
db = DatabaseManager(":memory:")
db.save_organization(Organization(name="سازمان نمونه — بررسی نسخه ۱٫۲"))
db.add_asset(Asset("A001", "ساختمان مرکزی", "1402/01/01", "1402/01/01", 12000000000,
    prior_depreciation=1200000000, useful_life=25, asset_group="building", tag_number="2/222222",
    account_code="102008", account_name="ساختمان", reserve_account_code="790001001",
    custody_kind="person", custodian="علی رضایی", custody_date="1405/01/10",
    cost_entries=[CostEntry("C1", "تکمیل تأسیسات", "1404/04/10", 3000000000,
        prior_depreciation=150000000, useful_life=25),
        CostEntry("C2", "بازسازی طبقه دوم", "1405/06/16", 1500000000, useful_life=25)]))
db.add_asset(Asset("A002", "زمین مجموعه", "1404/01/01", "1404/01/01", 15000000000,
    asset_group="land", tag_number="1/111111"))
db.add_asset(Asset("A003", "نرم‌افزار حسابداری", "1404/01/01", "1404/01/01", 360000000,
    prior_depreciation=120000000, useful_life=3, asset_group="software", tag_number="3/333333",
    custody_kind="person", custodian="مریم احمدی", custody_date="1404/01/10"))
db.add_asset(Asset("A004", "امتیاز برق", "1404/01/01", "1404/01/01", 500000000,
    asset_group="rights"))
out = Path(__file__).resolve().parent.parent / ".build_tools" / "ui-v12"
out.mkdir(parents=True, exist_ok=True)
window = MainWindow(db)
window.wait_for_data()
window.show()
app.processEvents()
window.grab().save(str(out / "main.png"))
for widget, name in [(AssetDialog(window, db.get_asset("A001")), "asset.png"),
                     (AssetDetailsDialog(window, "A001"), "costs.png"),
                     (CustodyDialog(window, db.get_asset("A001")), "transfer.png")]:
    widget.show()
    app.processEvents()
    widget.grab().save(str(out / name))
    widget.close()
window.close()
db.close()
print(out)
