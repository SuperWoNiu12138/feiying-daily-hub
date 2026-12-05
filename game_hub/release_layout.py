"""Launchers of a published install: <root>/client.cmd, <root>/mcp.cmd and <root>/versions/GameDailyHub-vX.

client.cmd is what users double-click and what the optional elevated task runs; mcp.cmd is a stable
MCP command that survives updates. Both always point at exactly one release folder."""
import os
from pathlib import Path

RELEASE_PREFIX = 'GameDailyHub-v'
VERSIONS = 'versions'

CLIENT = r'''@echo off
rem Elevated already (e.g. started by the GameDailyHub scheduled task): start the current release directly.
fltmc >nul 2>&1
if not errorlevel 1 goto start
rem Not elevated: use the optional elevated task when the user enabled it, so no UAC prompt appears.
rem Only a task that runs this very file: one left by a deleted or moved folder would start nothing.
if /i "%~1"=="--background" (set "TASK=GameDailyHub-Background") else (set "TASK=GameDailyHub")
schtasks /query /tn "%TASK%" /xml 2>nul | "%SystemRoot%\System32\find.exe" /i "%~dp0client.cmd" >nul
if errorlevel 1 goto start
schtasks /run /tn "%TASK%" >nul
exit /b
:start
start "" "%~dp0{folder}\GameDailyHub.exe" %*
'''

MCP = '@"%~dp0{folder}\\GameDailyHubMCP.exe" %*\r\n'
# A fixed-path icon beside client.cmd (user, 2026-11-10): a shortcut to client.cmd pointed at it keeps its picture
# after updates, while an icon taken from a release folder disappears with that folder.
ICON = 'client.ico'
ICON_SOURCE = '_internal/assets/hub.ico'


def release_folder(version):
    return f'{VERSIONS}\\{RELEASE_PREFIX}{version}'


def write_launchers(root: Path, version: str):
    folder = release_folder(version)
    if not (Path(root) / folder / 'GameDailyHub.exe').is_file():
        raise ValueError(f'缺少 {folder}\\GameDailyHub.exe，未切换启动入口')
    # cmd.exe reads batch files in the OEM code page: keep them ASCII with CRLF.
    (Path(root) / 'client.cmd').write_bytes(CLIENT.format(folder=folder).replace('\n', '\r\n').encode('ascii'))
    (Path(root) / 'mcp.cmd').write_bytes(MCP.format(folder=folder).encode('ascii'))
    write_icon(root, folder)


def write_icon(root: Path, folder: str):
    """Copy the release's icon to <root>/client.ico in place; a missing or locked icon never blocks a switch."""
    target = Path(root) / ICON
    try:
        data = (Path(root) / folder / ICON_SOURCE).read_bytes()
        if not target.is_file() or target.read_bytes() != data:
            target.write_bytes(data)
    except OSError:
        pass


def installed_versions(root: Path):
    base = Path(root) / VERSIONS
    if not base.is_dir():
        return []
    return sorted(p.name[len(RELEASE_PREFIX):] for p in base.iterdir()
                  if p.is_dir() and p.name.startswith(RELEASE_PREFIX) and (p / 'GameDailyHub.exe').is_file())


def unblock(folder: Path):
    """Drop Windows' downloaded-from-internet mark (Zone.Identifier) from a release's own files.

    A zip extracted without "Unblock" marks every file, and .NET then refuses to load
    pythonnet's Python.Runtime.dll, so the window never opens. Returns how many were unblocked."""
    count = 0
    for directory, _, files in os.walk(folder):
        for name in files:
            try:
                os.remove(os.path.join(directory, name) + ':Zone.Identifier')
                count += 1
            except FileNotFoundError:
                pass
    return count
