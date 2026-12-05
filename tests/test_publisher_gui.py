import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import base64
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from PyQt6.QtWidgets import QApplication
from core.windows_dpapi import transform
from publisher_tools.issuer_service import LicenseIssuer, PublisherError, normalize_device
from publisher_tools.window import PublisherWindow
from services.license_service import LicenseService
from ui.theme import apply_theme


class PublisherGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        apply_theme(cls.app)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        key = Ed25519PrivateKey.generate()
        public = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        self.keys = {hashlib.sha256(public).hexdigest()[:16]: base64.b64encode(public).decode()}
        raw = key.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption())
        self.key_path = self.root / "signing-key.dpapi"
        self.key_path.write_bytes(transform(raw))
        self.issuer = LicenseIssuer(self.key_path, self.keys)

    def tearDown(self):
        self.temp.cleanup()

    def validate(self, path, device="A" * 64):
        return LicenseService(True, self.root / "licensing", self.keys, device).validate(json.loads(path.read_text(encoding="utf-8")))

    def test_copied_whitespace_and_persian_digits_are_normalized(self):
        self.assertEqual(normalize_device(" \u200e" + "ab" * 32 + "\n"), "AB" * 32)
        self.assertEqual(normalize_device("۴" * 64), "4" * 64)
        for value in ("A" * 63, "G" * 64, ""):
            with self.assertRaises(PublisherError):
                normalize_device(value)

    def test_signed_permanent_and_dated_licenses_match_client(self):
        path = self.issuer.issue("A" * 64, "صندوق فرهنگیان", self.root / "permanent.amval-license")
        self.assertIsNone(self.validate(path)["expires_at"])
        expiry = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
        path = self.issuer.issue("A" * 64, "مشتری", self.root / "dated.amval-license", expiry)
        self.assertEqual(self.validate(path)["expires_at"], expiry)

    def test_invalid_fields_and_wrong_key_never_create_output(self):
        destination = self.root / "invalid.amval-license"
        for device, customer, expiry in (("A" * 63, "مشتری", None), ("A" * 64, "", None),
                ("A" * 64, "مشتری", (datetime.now(timezone.utc) - timedelta(days=1)).isoformat())):
            with self.assertRaises(PublisherError):
                self.issuer.issue(device, customer, destination, expiry)
        with self.assertRaises(PublisherError):
            LicenseIssuer(self.key_path, {"different": "key"}).issue("A" * 64, "مشتری", destination)
        self.assertFalse(destination.exists())

    def test_existing_file_and_failed_publication_are_preserved(self):
        destination = self.root / "existing.amval-license"
        destination.write_bytes(b"previous valid file")
        with self.assertRaises(PublisherError):
            self.issuer.issue("A" * 64, "مشتری", destination)
        self.assertEqual(destination.read_bytes(), b"previous valid file")
        with patch("publisher_tools.issuer_service.os.rename", side_effect=PermissionError("file locked")):
            with self.assertRaises(PublisherError):
                self.issuer.issue("A" * 64, "مشتری", self.root / "failed.amval-license")
        self.assertFalse(list(self.root.glob(".issuing_*")))
        self.assertFalse((self.root / "failed.amval-license").exists())

    def test_gui_issues_license_and_cancel_does_not_write(self):
        window = PublisherWindow(self.issuer, self.root)
        window.customer.setText("صندوق فرهنگیان")
        window.device.setText(" A" + "A" * 63 + " ")
        destination = self.root / "customer.amval-license"
        with patch("publisher_tools.window.PersianFileDialog.getSaveFileName", return_value=(str(destination), "")):
            window.generate()
        self.assertEqual(self.validate(destination)["customer"], "صندوق فرهنگیان")
        self.assertEqual(window.device.text(), "A" * 64)
        self.assertTrue(window.folder_button.isEnabled())
        previous = destination.read_bytes()
        with patch("publisher_tools.window.PersianFileDialog.getSaveFileName", return_value=("", "")):
            window.generate()
        self.assertEqual(destination.read_bytes(), previous)
        window.close()

    def test_gui_enforces_jalali_day_limits_and_expiration(self):
        window = PublisherWindow(self.issuer, self.root)
        self.assertFalse(window.date_widget.isEnabled())
        window.validity.setCurrentIndex(1)
        self.assertTrue(window.date_widget.isEnabled())
        window.month.setValue(7)
        window.day.setValue(31)
        self.assertEqual(window.day.value(), 30)
        self.assertIsNotNone(window.expiry())
        window.customer.setText("مشتری")
        window.device.setText("A" * 64)
        destination = self.root / "dated_from_gui.amval-license"
        with patch("publisher_tools.window.PersianFileDialog.getSaveFileName", return_value=(str(destination), "")):
            window.generate()
        self.assertIsNotNone(self.validate(destination)["expires_at"])
        window.close()

    def test_gui_missing_key_blocks_issuance(self):
        window = PublisherWindow(LicenseIssuer(self.root / "missing.dpapi", self.keys), self.root)
        self.assertFalse(window.generate_button.isEnabled())
        self.assertIn("کلید ناشر", window.key_status.text())
        window.close()

    def test_portable_backup_issues_without_original_dpapi_file(self):
        backup = self.issuer.export_encrypted(self.root / "portable.pem", "Test-backup-password-2026")
        original_key = self.key_path.read_bytes()
        self.key_path.unlink()
        recipient = LicenseIssuer(self.root / "other-computer/missing.dpapi", self.keys)
        with patch("publisher_tools.issuer_service.transform", side_effect=AssertionError("DPAPI must not be called")):
            unlocked = recipient.unlock_backup(backup, "Test-backup-password-2026")
            destination = unlocked.issue("A" * 64, "مشتری منتقل‌شده", self.root / "portable.amval-license")
            self.assertEqual(self.validate(destination)["customer"], "مشتری منتقل‌شده")
        self.assertFalse(recipient.key_path.exists())
        self.assertNotIn(original_key, backup.read_bytes())
        self.assertTrue(backup.read_bytes().startswith(b"-----BEGIN ENCRYPTED PRIVATE KEY-----"))

    def test_portable_backup_rejects_wrong_password_and_foreign_key(self):
        backup = self.issuer.export_encrypted(self.root / "portable.pem", "Test-backup-password-2026")
        with self.assertRaises(PublisherError):
            self.issuer.unlock_backup(backup, "Wrong-password")
        with self.assertRaises(PublisherError):
            LicenseIssuer(self.root / "missing.dpapi", {"foreign": "key"}).unlock_backup(backup, "Test-backup-password-2026")
        plain = self.root / "unencrypted.pem"
        key, _ = self.issuer.signing_identity()
        plain.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        with self.assertRaises(PublisherError):
            self.issuer.unlock_backup(plain, "Test-backup-password-2026")

    def test_backup_requires_strong_password_and_never_overwrites(self):
        backup = self.root / "portable.pem"
        with self.assertRaises(PublisherError):
            self.issuer.export_encrypted(backup, "123456")
        self.assertFalse(backup.exists())
        self.issuer.export_encrypted(backup, "Test-backup-password-2026")
        before = backup.read_bytes()
        with self.assertRaises(PublisherError):
            self.issuer.export_encrypted(backup, "Other-backup-password-2026")
        self.assertEqual(before, backup.read_bytes())

    def test_gui_backup_and_unlock_without_local_key(self):
        window = PublisherWindow(self.issuer, self.root)
        backup = self.root / "gui-backup.pem"
        with patch("publisher_tools.window.QInputDialog.getText", side_effect=[("Test-backup-password-2026", True)] * 2), patch(
                "publisher_tools.window.PersianFileDialog.getSaveFileName", return_value=(str(backup), "")):
            window.export_key_backup()
        self.assertTrue(backup.is_file())
        window.close()
        remote = PublisherWindow(LicenseIssuer(self.root / "other/missing.dpapi", self.keys), self.root)
        self.assertFalse(remote.generate_button.isEnabled())
        with patch("publisher_tools.window.QInputDialog.getText", return_value=("Test-backup-password-2026", True)), patch(
                "publisher_tools.window.PersianFileDialog.getOpenFileName", return_value=(str(backup), "")):
            remote.unlock_key_backup()
        self.assertTrue(remote.generate_button.isEnabled())
        self.assertFalse(remote.issuer.key_path.exists())
        remote.close()
