"""User-authorized administrator startup via the standard Windows UAC prompt."""
import os
import subprocess
import sys
from pathlib import Path
from xml.sax.saxutils import escape

from .paths import install_root


def is_admin():
    if os.name != 'nt':
        return False
    import ctypes
    return bool(ctypes.windll.shell32.IsUserAnAdmin())


def launch_elevated(command, directory):
    import ctypes
    from ctypes import wintypes
    shell = ctypes.WinDLL('shell32', use_last_error=True)
    shell.ShellExecuteW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR,
                                   wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_int]
    shell.ShellExecuteW.restype = wintypes.HINSTANCE
    ctypes.set_last_error(0)
    result = shell.ShellExecuteW(None, 'runas', command[0], subprocess.list2cmdline(command[1:]),
                                str(Path(directory).resolve()), 1)
    if not result or result <= 32:
        if ctypes.get_last_error() == 1223:
            raise ValueError('已取消 Windows 管理员权限确认，平台未启动；可再次启动并确认')
        raise ValueError('无法以管理员权限启动小助手，请检查 Windows 权限提示')


# Installed by the user with scripts/install-elevated-task.cmd (one UAC prompt, 2026-10-27 authorization):
# on-demand "run with highest privileges" tasks that start client.cmd, so later starts need no prompt.
ELEVATED_TASKS = {False: 'GameDailyHub', True: 'GameDailyHub-Background'}


def _schtasks(*args):
    return subprocess.run(['schtasks', *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


def elevated_task_installed(background=False):
    """True only for a task that starts this install's client.cmd: one left by a deleted or moved folder starts nothing."""
    if os.name != 'nt':
        return False
    try:
        result = _schtasks('/query', '/tn', ELEVATED_TASKS[background], '/xml')
    except OSError:
        return False
    client = escape(str(install_root() / 'client.cmd')).casefold()
    return result.returncode == 0 and client in result.stdout.decode('oem', 'replace').casefold()


TASK_XML = '''<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>绯英小助手：以管理员权限启动本机平台（仅手动/平台触发，无开机自启）</Description></RegistrationInfo>
  <Triggers />
  <Principals><Principal id="Author"><UserId>{user}</UserId><LogonType>InteractiveToken</LogonType><RunLevel>HighestAvailable</RunLevel></Principal></Principals>
  <Settings>
    <MultipleInstancesPolicy>Parallel</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <ExecutionTimeLimit>PT5M</ExecutionTimeLimit>
  </Settings>
  <Actions Context="Author"><Exec><Command>{conhost}</Command><Arguments>--headless cmd.exe /c ""{client}"{extra}"</Arguments><WorkingDirectory>{root}</WorkingDirectory></Exec></Actions>
</Task>
'''


def set_elevated_tasks(enabled, client):
    """Create or remove both prompt-free startup tasks; only an elevated platform can do this."""
    import tempfile
    if not is_admin():
        raise ValueError('需要平台以管理员身份运行才能修改此设置')
    for background, name in ELEVATED_TASKS.items():
        if not enabled:
            if elevated_task_installed(background):
                _schtasks('/delete', '/tn', name, '/f')
            continue
        xml = TASK_XML.format(user=escape(f"{os.environ.get('USERDOMAIN', '')}\\{os.environ.get('USERNAME', '')}"),
                              conhost=escape(str(Path(os.environ.get('WINDIR', r'C:\Windows')) / 'System32' / 'conhost.exe')),
                              client=escape(str(client)), extra=' --background' if background else '',
                              root=escape(str(Path(client).parent)))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / (name + '.xml')
            path.write_text(xml, encoding='utf-16')
            if _schtasks('/create', '/tn', name, '/xml', str(path), '/f').returncode != 0:
                raise ValueError('创建计划任务失败，请确认平台以管理员身份运行')
    return {'enabled': all(elevated_task_installed(b) for b in ELEVATED_TASKS)}


def run_elevated_task(background=False):
    if _schtasks('/run', '/tn', ELEVATED_TASKS[background]).returncode != 0:
        raise ValueError('无法通过已安装的管理员计划任务启动小助手，请重新运行 install-elevated-task.cmd')


def relaunch_desktop_if_needed():
    if os.name != 'nt' or is_admin():
        return False
    command = [sys.executable, *sys.argv[1:]] if getattr(sys, 'frozen', False) else [sys.executable, *sys.argv]
    launch_elevated(command, Path.cwd())
    return True
