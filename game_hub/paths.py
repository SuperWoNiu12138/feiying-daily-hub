from __future__ import annotations

import hashlib
import os
import sys
from pathlib import Path

from .version import VERSION

SOURCE_ROOT = Path(__file__).resolve().parent.parent
SERVICE_ID = "game-daily-hub"


def default_data_dir() -> Path:
    configured = os.environ.get("GAME_HUB_DATA")
    if configured:
        return Path(configured).resolve()
    return install_root() / "data"


def install_root() -> Path:
    """Folder that owns data/, client.cmd and the release folders.

    Published zip: <root>/versions/GameDailyHub-vX/GameDailyHub.exe, so updates add a
    versions/ folder and keep <root>/data. This checkout: <root>/desktop/GameDailyHub-vX.
    A release folder copied anywhere else is a portable client with its own data/."""
    if not getattr(sys, "frozen", False):
        return SOURCE_ROOT
    executable_dir = Path(sys.executable).resolve().parent
    if executable_dir.parent.name.lower() == "versions":
        return executable_dir.parent.parent
    checkout = executable_dir.parent.parent
    if (checkout / "pyproject.toml").is_file() and (checkout / "game_hub").is_dir():
        return checkout
    return executable_dir


def data_identity(directory: Path) -> str:
    return hashlib.sha256(os.path.normcase(str(directory.resolve())).encode("utf-8")).hexdigest()


def desktop_command(directory: Path, port: int, background: bool = True) -> list[str]:
    if getattr(sys, "frozen", False):
        executable = Path(sys.executable).with_name("GameDailyHub.exe")
        command = [str(executable)]
    else:
        bundled = SOURCE_ROOT / "desktop" / f"GameDailyHub-v{VERSION}" / "GameDailyHub.exe"
        if bundled.is_file():
            command = [str(bundled)]
        else:
            pythonw = Path(sys.executable).with_name("pythonw.exe")
            command = [str(pythonw if pythonw.is_file() else Path(sys.executable)), str(SOURCE_ROOT / "desktop_entry.py")]
    command += ["--data-dir", str(directory.resolve()), "--port", str(port)]
    if background:
        command.append("--background")
    return command
