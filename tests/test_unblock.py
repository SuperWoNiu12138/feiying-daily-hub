import os

import pytest

from game_hub import desktop
from game_hub.release_layout import unblock

pytestmark = pytest.mark.skipif(os.name != "nt", reason="NTFS alternate data streams")


def mark(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")
    try:
        (path.parent / (path.name + ":Zone.Identifier")).write_text("[ZoneTransfer]\nZoneId=3\n")
    except OSError:
        pytest.skip("filesystem has no alternate data streams")


def marked(path):
    return os.path.exists(str(path) + ":Zone.Identifier")


def test_unblock_clears_downloaded_mark_from_every_release_file(tmp_path):
    release = tmp_path / "GameDailyHub-v1"
    runtime = release / "_internal" / "pythonnet" / "runtime" / "Python.Runtime.dll"
    exe = release / "GameDailyHub.exe"
    mark(runtime)
    mark(exe)
    clean = release / "_internal" / "clean.pyd"
    clean.write_bytes(b"y")
    assert unblock(release) == 2
    assert not marked(runtime) and not marked(exe)
    assert runtime.read_bytes() == b"x" and clean.read_bytes() == b"y"
    assert unblock(release) == 0


def test_blocked_runtime_failure_explains_how_to_unblock(monkeypatch, tmp_path):
    monkeypatch.setattr(desktop, "install_root", lambda: tmp_path)
    hint = desktop.startup_hint(RuntimeError(
        r"Failed to resolve Python.Runtime.Loader.Initialize from C:\x\Python.Runtime.dll"))
    assert f"Get-ChildItem -Recurse '{tmp_path}' | Unblock-File" in hint
    assert desktop.startup_hint(RuntimeError("本地服务启动超时")) == ""
