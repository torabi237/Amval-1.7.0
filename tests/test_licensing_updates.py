import base64
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import zipfile
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from core.product import PRODUCT_ID
from core.signatures import sign_envelope, verify_envelope
from services.license_service import LicenseService, LicenseError, LICENSE_DOMAIN
from services.update_service import UpdateService, UpdateError, UPDATE_DOMAIN
from core.windows_dpapi import transform


class LicensingAndUpdateTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.key = Ed25519PrivateKey.generate()
        public = self.key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        self.keys = {"test": base64.b64encode(public).decode()}
        self.now = datetime.now(timezone.utc)
        self.device = "A" * 64
        self.service = LicenseService(True, self.root / "licensing", self.keys, self.device, lambda: self.now)
        self.payload = {"product": PRODUCT_ID, "license_id": "test-license", "customer": "مشتری آزمایشی",
                        "device": self.device, "issued_at": self.now.isoformat(), "expires_at": None}

    def tearDown(self):
        self.temporary.cleanup()

    def write_license(self, payload=None):
        path = self.root / "input.amval-license"
        path.write_text(json.dumps(sign_envelope(self.key, "test", LICENSE_DOMAIN, payload or self.payload)), encoding="utf-8")
        return path

    def test_license_is_device_bound_and_preserved_after_invalid_import(self):
        self.service.install(self.write_license())
        before = self.service.path.read_bytes()
        bad = dict(self.payload, device="B" * 64)
        with self.assertRaises(LicenseError):
            self.service.install(self.write_license(bad))
        self.assertEqual(self.service.path.read_bytes(), before)
        self.assertEqual(self.service.require_valid()["customer"], "مشتری آزمایشی")

    def test_altered_signature_expiry_and_future_issue_are_rejected(self):
        envelope = sign_envelope(self.key, "test", LICENSE_DOMAIN, self.payload)
        envelope["payload"]["customer"] = "tampered"
        with self.assertRaises(LicenseError):
            self.service.validate(envelope)
        for payload in (dict(self.payload, expires_at=(self.now - timedelta(days=1)).isoformat()),
                        dict(self.payload, issued_at=(self.now + timedelta(days=1)).isoformat()),
                        dict(self.payload, product="another-product")):
            with self.assertRaises(LicenseError):
                self.service.validate(sign_envelope(self.key, "test", LICENSE_DOMAIN, payload))

    def test_missing_license_and_post_activation_expiry_are_enforced(self):
        with self.assertRaises(LicenseError):
            self.service.require_valid()
        self.service.install(self.write_license(dict(self.payload, expires_at=(self.now + timedelta(hours=1)).isoformat())))
        self.now += timedelta(hours=2)
        with self.assertRaises(LicenseError):
            self.service.require_valid()

    def test_signature_domains_cannot_be_substituted(self):
        envelope = sign_envelope(self.key, "test", LICENSE_DOMAIN, self.payload)
        with self.assertRaises(ValueError):
            verify_envelope(envelope, UPDATE_DOMAIN, self.keys)

    def write_update(self, version="1.2.0", minimum="1.0.0", alter=False, extra=False):
        content = b"MZ" + b"test installer content"
        payload = {"product": PRODUCT_ID, "version": version, "minimum_version": minimum,
                   "size": len(content), "sha256": hashlib.sha256(content).hexdigest(), "published_at": self.now.isoformat()}
        path = self.root / "update.amval-update"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("manifest.json", json.dumps(sign_envelope(self.key, "test", UPDATE_DOMAIN, payload)))
            archive.writestr("setup.exe", content[:-1] + b"!" if alter else content)
            if extra:
                archive.writestr("../../unwanted.txt", b"unsafe")
        return path

    def test_valid_update_and_tampered_payload(self):
        service = UpdateService(self.root / "updates", self.keys, "1.1.0")
        result = service.prepare(self.write_update())
        self.assertEqual(result.version, "1.2.0")
        old = result.installer.read_bytes()
        with self.assertRaises(UpdateError):
            service.prepare(self.write_update(alter=True))
        self.assertEqual(result.installer.read_bytes(), old)
        self.assertFalse(list((self.root / "updates").glob(".update_*")))

    def test_downgrades_incompatible_versions_and_extra_zip_entries_are_rejected(self):
        service = UpdateService(self.root / "updates", self.keys, "1.1.0")
        for args in ({"version": "1.1.0"}, {"version": "1.0.9"}, {"minimum": "1.1.1"}, {"extra": True}):
            with self.assertRaises(UpdateError):
                service.prepare(self.write_update(**args))
        self.assertFalse((self.root / "unwanted.txt").exists())

    def test_signed_version_with_path_components_is_rejected(self):
        with self.assertRaises(UpdateError):
            UpdateService(self.root / "updates", self.keys).prepare(self.write_update(version="../1.2.0"))

    def test_dpapi_round_trip(self):
        protected = transform(b"test signing material")
        self.assertNotEqual(protected, b"test signing material")
        self.assertEqual(transform(protected, decrypt=True), b"test signing material")
