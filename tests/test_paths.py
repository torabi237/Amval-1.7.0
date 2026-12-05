import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from core.paths import PROJECT_ROOT, data_directory, default_database_path, resource_path
from database.db_manager import DatabaseManager


class InstalledPathsTests(unittest.TestCase):
    def test_development_retains_existing_database(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(sys, "frozen", False, create=True):
            self.assertEqual(default_database_path(), PROJECT_ROOT / "data/assets.db")

    def test_installed_data_is_separate_from_application(self):
        with patch.dict(os.environ, {"LOCALAPPDATA": "C:/Users/example/AppData/Local"}, clear=True), patch.object(sys, "frozen", True, create=True):
            self.assertEqual(data_directory(), Path("C:/Users/example/AppData/Local/Amval/data"))

    def test_resources_use_bundle_directory(self):
        with patch.object(sys, "_MEIPASS", "C:/application/_internal", create=True):
            self.assertEqual(resource_path("assets/amval.ico"), Path("C:/application/_internal/assets/amval.ico"))

    def test_database_override_is_evaluated_at_construction(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"AMVAL_DATA_DIR": directory}):
            db = DatabaseManager()
            try:
                self.assertEqual(Path(db.path), Path(directory).resolve() / "assets.db")
                self.assertTrue(Path(db.path).is_file())
            finally:
                db.close()
