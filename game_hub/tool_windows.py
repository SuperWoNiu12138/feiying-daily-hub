"""Show an existing tool window without forwarding any execution arguments."""
import os
import time


def show_existing(processes):
    if os.name != "nt":
        return False
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetWindow.restype = wintypes.HWND
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.ShowWindowAsync.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]
    pids = {p.pid for p in processes}
    candidates = []
    denied = False

    @callback_type
    def visit(window, _):
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(window, ctypes.byref(pid))
        if pid.value not in pids:
            return True
        # Tauri has a visible, untitled event window even while the real GUI is
        # hidden in the tray. IME, tray, tool and owned helper windows do not
        # establish that the application is open for the user.
        style = user32.GetWindowLongW(window, -20)
        if not user32.GetWindowTextLengthW(window) or style & (0x80 | 0x08000000) or user32.GetWindow(window, 4):
            return True
        candidates.append((bool(style & 0x40000), bool(user32.IsWindowVisible(window)), window))
        return True

    user32.EnumWindows(visit, 0)
    for _, _, window in sorted(candidates, key=lambda row: row[:2], reverse=True):
        ctypes.set_last_error(0)
        accepted = user32.ShowWindowAsync(window, 9)  # Restore also shows tray-hidden windows.
        denied |= not accepted and ctypes.get_last_error() == 5
        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline:
            if user32.IsWindowVisible(window) and not user32.IsIconic(window):
                user32.SetForegroundWindow(window)
                return True
            time.sleep(.05)
    if denied:
        raise PermissionError("Windows 拒绝跨权限恢复窗口")
    return False


def restore_elevated(root):
    """Request UAC for a window-only helper, never an elevated task worker."""
    return run_elevated_helper(['--restore-maa-window', str(root)])


def run_elevated_helper(args, module='game_hub.tool_windows'):
    import ctypes
    import subprocess
    import sys
    from ctypes import wintypes
    from pathlib import Path

    class ShellExecuteInfo(ctypes.Structure):
        _fields_ = [('cbSize', wintypes.DWORD), ('fMask', wintypes.ULONG), ('hwnd', wintypes.HWND),
                    ('lpVerb', wintypes.LPCWSTR), ('lpFile', wintypes.LPCWSTR),
                    ('lpParameters', wintypes.LPCWSTR), ('lpDirectory', wintypes.LPCWSTR),
                    ('nShow', ctypes.c_int), ('hInstApp', wintypes.HINSTANCE), ('lpIDList', wintypes.LPVOID),
                    ('lpClass', wintypes.LPCWSTR), ('hkeyClass', wintypes.HKEY), ('dwHotKey', wintypes.DWORD),
                    ('hIcon', wintypes.HANDLE), ('hProcess', wintypes.HANDLE)]

    if not getattr(sys, 'frozen', False):
        args = ['-m', module, *args]
    info = ShellExecuteInfo(cbSize=ctypes.sizeof(ShellExecuteInfo), fMask=0x40 | 0x400,
                            lpVerb='runas', lpFile=sys.executable,
                            lpParameters=subprocess.list2cmdline(args),
                            lpDirectory=str(Path(__file__).resolve().parent.parent), nShow=0)
    shell = ctypes.WinDLL('shell32', use_last_error=True)
    shell.ShellExecuteExW.argtypes = [ctypes.POINTER(ShellExecuteInfo)]
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    if not shell.ShellExecuteExW(ctypes.byref(info)):
        if ctypes.get_last_error() == 1223:
            raise ValueError('已取消 Windows 权限确认，MaaEnd 操作未执行')
        raise ValueError('无法请求 MaaEnd 操作权限，请检查 Windows 权限提示')
    try:
        if kernel.WaitForSingleObject(info.hProcess, 50000) != 0:
            raise ValueError('MaaEnd 辅助操作尚未确认，请核对软件状态，不要重复开始')
        code = wintypes.DWORD()
        if not kernel.GetExitCodeProcess(info.hProcess, ctypes.byref(code)) or code.value != 0:
            raise ValueError('MaaEnd 辅助操作未完成，可能请求已取消、实例变化或按钮不可用，请核对软件状态')
        return True
    finally:
        kernel.CloseHandle(info.hProcess)


def maa_window_handle(root):
    import ctypes
    from ctypes import wintypes
    from .adapters import tool_processes
    user32 = ctypes.WinDLL('user32', use_last_error=True)
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    pids = {p.pid for p in tool_processes(root)}
    handles = []
    callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    @callback
    def visit(window, _):
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(window, ctypes.byref(pid))
        name = ctypes.create_unicode_buffer(512)
        user32.GetWindowTextW(window, name, 512)
        if pid.value in pids and name.value.startswith('MaaEnd ') and user32.IsWindowVisible(window):
            handles.append(window)
        return True
    user32.EnumWindows(visit, 0)
    if len(handles)!=1: raise ValueError('MaaEnd 主窗口不唯一或不可见，未点击按钮')
    return handles[0]


def restore_main():
    import sys
    from pathlib import Path
    from .adapters import tool_processes
    # This isolated entry has no server, store, task queue or game input path.
    if len(sys.argv) != 3 or sys.argv[1] != '--restore-maa-window':
        raise SystemExit(2)
    root = Path(sys.argv[2]).resolve()
    if not (root/'MaaEnd.exe').is_file():
        raise SystemExit(2)
    raise SystemExit(0 if show_existing(tool_processes(root)) else 1)


if __name__ == '__main__':
    restore_main()
