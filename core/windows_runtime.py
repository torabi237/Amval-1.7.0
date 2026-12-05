"""Keep a marker while installed UI is open so the installer can require closure."""
import ctypes
from ctypes import wintypes
import os
import sys


class ApplicationMarker:
    def __init__(self):
        self.handle = None
        if os.name == "nt" and getattr(sys, "frozen", False):
            self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            self.kernel.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
            self.kernel.CreateMutexW.restype = wintypes.HANDLE
            self.kernel.CloseHandle.argtypes = [wintypes.HANDLE]
            self.handle = self.kernel.CreateMutexW(None, False, r"Local\Amval-SaminAfzar-Running")

    def close(self):
        if self.handle:
            self.kernel.CloseHandle(self.handle)
            self.handle = None

    def __del__(self):
        self.close()
