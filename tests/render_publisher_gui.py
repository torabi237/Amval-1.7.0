import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import sys
root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root))
from test_publisher_gui import PublisherGuiTests
from publisher_tools.window import PublisherWindow

PublisherGuiTests.setUpClass()
fixture = PublisherGuiTests()
fixture.setUp()
try:
    window = PublisherWindow(fixture.issuer, fixture.root)
    window.customer.setText("صندوق فرهنگیان")
    window.device.setText("A" * 64)
    window.show()
    fixture.app.processEvents()
    window.grab().save(str(root / ".build_tools/publisher-preview.png"))
    window.close()
finally:
    fixture.tearDown()
