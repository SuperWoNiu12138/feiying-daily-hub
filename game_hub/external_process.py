"""Launch foreign executables without inheriting PyInstaller's DLL directory."""
import os
import subprocess
import sys
import threading
from contextlib import contextmanager

_lock = threading.RLock()


@contextmanager
def foreign_dll_directory():
    if os.name != 'nt' or not getattr(sys, 'frozen', False):
        yield
        return
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.GetDllDirectoryW.argtypes = [wintypes.DWORD, wintypes.LPWSTR]
    kernel.SetDllDirectoryW.argtypes = [wintypes.LPCWSTR]
    with _lock:
        previous = ctypes.create_unicode_buffer(32768)
        if kernel.GetDllDirectoryW(len(previous), previous) >= len(previous):
            raise OSError('DLL 目录过长，未启动外部软件')
        if not kernel.SetDllDirectoryW(None):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            yield
        finally:
            kernel.SetDllDirectoryW(previous.value or None)


def windows_powershell_env():
    """This process's environment without PSModulePath: one inherited from PowerShell 7 (a client started from its
    console) keeps Windows PowerShell from loading its own modules."""
    import os
    return {key: value for key, value in os.environ.items() if key.upper() != 'PSMODULEPATH'}


def popen(command, **kwargs):
    with foreign_dll_directory():
        return subprocess.Popen(command, **kwargs)
