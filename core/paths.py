"""Resource and writable-data paths for development and installed builds."""
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def resource_path(relative: str) -> Path:
    return Path(getattr(sys, "_MEIPASS", PROJECT_ROOT)) / relative


def data_directory() -> Path:
    override = os.environ.get("AMVAL_DATA_DIR")
    if override:
        return Path(override).expanduser().resolve()
    if getattr(sys, "frozen", False):
        local = os.environ.get("LOCALAPPDATA")
        return (Path(local) if local else Path.home() / "AppData" / "Local") / "Amval" / "data"
    return PROJECT_ROOT / "data"


def default_database_path() -> Path:
    return data_directory() / "assets.db"
