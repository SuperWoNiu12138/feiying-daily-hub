"""Remove obsolete desktop releases after their processes have exited."""
from __future__ import annotations

import logging
import re
import shutil
import sys
from pathlib import Path

import psutil


def cleanup_releases(current: Path):
    current = current.resolve()
    parent = current.parent
    current_match = re.fullmatch(r"GameDailyHub-v(\d+)\.(\d+)\.(\d+)", current.name)
    if parent.name not in ("desktop", "versions") or not current_match:
        return []
    version = tuple(map(int, current_match.groups()))
    busy = set()
    for proc in psutil.process_iter(["name", "exe"]):
        try:
            if proc.info["exe"]:
                path = Path(proc.info["exe"]).resolve()
                if path.is_relative_to(parent):
                    busy.add(path.parent)
            elif (proc.info["name"] or "").lower() in ("gamedailyhub.exe", "gamedailyhubmcp.exe"):
                return []  # Cannot determine which release is in use.
        except (psutil.Error, OSError):
            return []
    removed = []
    for folder in parent.iterdir():
        if folder.is_symlink() or not folder.is_dir() or getattr(folder, "is_junction", lambda: False)():
            continue
        candidate = re.fullmatch(r"GameDailyHub-v(\d+)\.(\d+)\.(\d+)", folder.name)
        if folder.name != "GameDailyHub" and (not candidate or tuple(map(int, candidate.groups())) >= version):
            continue
        target = folder.resolve()
        if target.parent != parent or target == current or target in busy:
            continue
        try:
            shutil.rmtree(target)
            removed.append(folder.name)
            logging.info("Removed obsolete release %s", folder.name)
        except OSError:
            logging.info("Release still in use; cleanup deferred: %s", folder.name)
    return removed


def cleanup_unused_releases():
    if getattr(sys, "frozen", False):
        return cleanup_releases(Path(sys.executable).parent)
    return []
