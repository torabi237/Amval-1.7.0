"""Standalone graphical license issuer for the publisher, never for customers."""
import sys
import json
from pathlib import Path
import tempfile
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QApplication
from core.paths import resource_path
from publisher_tools.window import PublisherWindow
from publisher_tools.issuer_service import LicenseIssuer, publisher_directory
from services.license_service import LicenseService
from core.fonts import font_family
from ui.theme import apply_theme
from ui.widgets import fit_to_screen


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("SaminAfzar License Manager")
    app.setOrganizationName("سمین افزار")
    app.setWindowIcon(QIcon(str(resource_path("assets/amval.ico"))))
    apply_theme(app)
    window = PublisherWindow()
    fit_to_screen(window)
    window.show()
    if len(sys.argv) == 3 and sys.argv[1] == "--check-publisher":
        result = {}
        try:
            app.processEvents()
            result["font"] = font_family() in ("B Nazanin", "Nazanin", "IRNazanin")
            result["key"] = bool(window.issuer.check_key())
            result["form_ready"] = window.generate_button.isEnabled()
            with tempfile.TemporaryDirectory(prefix="publisher_check_") as directory:
                source = window.issuer.issue(" A" + "A" * 63 + " ", "مشتری آزمایشی", Path(directory) / "check.amval-license")
                envelope = json.loads(source.read_text(encoding="utf-8"))
                payload = LicenseService(required=True, fingerprint="A" * 64).validate(envelope)
                result["license_signature"] = payload["customer"] == "مشتری آزمایشی" and payload["expires_at"] is None
                # Exercise portable recovery using a generated test key, never the real publisher key.
                import base64
                import hashlib
                import secrets
                from cryptography.hazmat.primitives import serialization
                from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
                from core.windows_dpapi import transform
                test_key = Ed25519PrivateKey.generate()
                public = test_key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
                public_keys = {hashlib.sha256(public).hexdigest()[:16]: base64.b64encode(public).decode("ascii")}
                test_path = Path(directory) / "test-key.dpapi"
                test_path.write_bytes(transform(test_key.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption())))
                test_issuer = LicenseIssuer(test_path, public_keys)
                password = secrets.token_urlsafe(32)
                backup = test_issuer.export_encrypted(Path(directory) / "test-backup.pem", password)
                test_path.unlink()
                portable = LicenseIssuer(test_path, public_keys).unlock_backup(backup, password)
                signed = portable.issue("A" * 64, "مشتری آزمایشی", Path(directory) / "portable.amval-license")
                checked = LicenseService(True, public_keys=public_keys, fingerprint="A" * 64).validate(json.loads(signed.read_text(encoding="utf-8")))
                result["portable_recovery"] = checked["customer"] == "مشتری آزمایشی" and not test_path.exists()
            result["ok"] = all(result.values())
        except Exception as error:
            result.update(ok=False, error=str(error))
        Path(sys.argv[2]).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        window.close()
        return 0 if result["ok"] else 1
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
