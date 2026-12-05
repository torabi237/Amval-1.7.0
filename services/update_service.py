"""Only publisher-signed update packages may launch an installer."""
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

from core.paths import data_directory, resource_path
from core.product import PRODUCT_ID, VERSION, version_tuple
from core.signatures import verify_envelope
from services.license_service import load_public_keys

UPDATE_DOMAIN = "AMVAL-UPDATE-v1"
MAX_SETUP_SIZE = 1024 * 1024 * 1024


class UpdateError(Exception):
    pass


@dataclass(frozen=True)
class PreparedUpdate:
    version: str
    installer: Path
    sha256: str


class UpdateService:
    def __init__(self, directory=None, public_keys=None, current_version=VERSION):
        self.directory = Path(directory) if directory else data_directory().parent / "updates"
        self.public_keys = public_keys
        self.current_version = current_version

    def prepare(self, package):
        temporary = None
        try:
            with zipfile.ZipFile(package) as archive:
                if sorted(archive.namelist()) != ["manifest.json", "setup.exe"]:
                    raise UpdateError("بسته به‌روزرسانی ساختار معتبر ندارد.")
                if archive.getinfo("manifest.json").file_size > 65536:
                    raise UpdateError("فهرست بسته بیش از حد بزرگ است.")
                manifest = verify_envelope(json.loads(archive.read("manifest.json")), UPDATE_DOMAIN,
                                           self.public_keys or load_public_keys())
                required = {"product", "version", "minimum_version", "sha256", "size", "published_at"}
                if set(manifest) != required or manifest["product"] != PRODUCT_ID:
                    raise UpdateError("بسته متعلق به این محصول نیست.")
                version = version_tuple(manifest["version"])
                current = version_tuple(self.current_version)
                if version <= current:
                    raise UpdateError("این بسته جدیدتر از نسخه نصب‌شده نیست.")
                if current < version_tuple(manifest["minimum_version"]):
                    raise UpdateError("ابتدا نسخه میانی مورد نیاز این بسته را نصب کنید.")
                size = manifest["size"]
                if type(size) is not int or not 0 < size <= MAX_SETUP_SIZE or archive.getinfo("setup.exe").file_size != size:
                    raise UpdateError("اندازه فایل نصب معتبر نیست.")
                self.directory.mkdir(parents=True, exist_ok=True)
                descriptor, name = tempfile.mkstemp(prefix=".update_", suffix=".tmp", dir=self.directory)
                temporary = Path(name)
                digest = hashlib.sha256()
                count = 0
                with os.fdopen(descriptor, "wb") as target, archive.open("setup.exe") as source:
                    for block in iter(lambda: source.read(1024 * 1024), b""):
                        count += len(block)
                        if count > size:
                            raise UpdateError("اندازه بسته با امضا مطابقت ندارد.")
                        digest.update(block)
                        target.write(block)
                    target.flush()
                    os.fsync(target.fileno())
                with temporary.open("rb") as stream:
                    header = stream.read(2)
                if count != size or digest.hexdigest() != manifest["sha256"] or header != b"MZ":
                    raise UpdateError("فایل نصب دستکاری شده یا ناقص است.")
                result = self.directory / f"Amval-Setup-{manifest['version']}-x64.exe"
                os.replace(temporary, result)
                temporary = None
                return PreparedUpdate(manifest["version"], result, digest.hexdigest())
        except UpdateError:
            raise
        except Exception as error:
            raise UpdateError(f"بسته به‌روزرسانی پذیرفته نشد.\n{error}") from error
        finally:
            if temporary:
                temporary.unlink(missing_ok=True)

    def schedule(self, prepared):
        if not getattr(sys, "frozen", False):
            raise UpdateError("نصب به‌روزرسانی از داخل نسخه نصب‌شده انجام می‌شود.")
        digest = hashlib.sha256()
        try:
            with prepared.installer.open("rb") as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(block)
            if digest.hexdigest() != prepared.sha256:
                raise UpdateError("فایل نصب پس از بررسی اولیه تغییر کرده است.")
            runner = self.directory / "run-update.ps1"
            runner.write_bytes(resource_path("assets/run-update.ps1").read_bytes())
            powershell = Path(os.environ.get("WINDIR", "C:/Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
            install_directory = Path(sys.executable).resolve().parent
            subprocess.Popen([str(powershell), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(runner),
                              "-ParentPid", str(os.getpid()), "-Installer", str(prepared.installer),
                              "-InstallDirectory", str(install_directory), "-ExpectedHash", prepared.sha256],
                             creationflags=subprocess.CREATE_NO_WINDOW, close_fds=True)
        except (OSError, ValueError) as error:
            raise UpdateError(f"شروع نصب به‌روزرسانی ممکن نشد.\n{error}") from error
