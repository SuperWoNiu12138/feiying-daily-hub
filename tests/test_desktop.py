from pathlib import Path

import httpx
import pytest

from game_hub import launcher, paths
from game_hub.desktop import DesktopLifecycle, EmbeddedServer


def test_data_stays_outside_frozen_internal_bundle(monkeypatch, tmp_path):
    monkeypatch.delenv("GAME_HUB_DATA", raising=False)
    monkeypatch.setattr(paths.sys, "frozen", True, raising=False)
    executable = tmp_path / "portable" / "GameDailyHub.exe"
    monkeypatch.setattr(paths.sys, "executable", str(executable))
    assert paths.default_data_dir() == executable.parent / "data"
    checkout = tmp_path / "checkout"
    (checkout / "game_hub").mkdir(parents=True)
    (checkout / "pyproject.toml").touch()
    monkeypatch.setattr(paths.sys, "executable", str(checkout / "desktop" / "GameDailyHub" / "GameDailyHub.exe"))
    assert paths.default_data_dir() == checkout / "data"


def test_frozen_mcp_bootstrap_targets_windowed_client(monkeypatch, tmp_path):
    monkeypatch.setattr(paths.sys, "frozen", True, raising=False)
    monkeypatch.setattr(paths.sys, "executable", str(tmp_path / "GameDailyHubMCP.exe"))
    command = paths.desktop_command(tmp_path / "data", 17322, background=True)
    assert Path(command[0]).name == "GameDailyHub.exe"
    assert command[-1] == "--background"
    assert "--mcp" not in command


def test_lazy_start_once_then_reuse(monkeypatch, tmp_path):
    running = False
    launches = []

    def launch(directory, port, background):
        nonlocal running
        launches.append((port, background))
        running = True

    monkeypatch.setattr(launcher, "probe", lambda *_: {"worker_running": True} if running else None)
    monkeypatch.setattr(launcher, "launch_desktop", launch)
    monkeypatch.setattr(launcher.time, "sleep", lambda _: None)
    assert launcher.ensure_platform(directory=tmp_path)["started"]
    assert not launcher.ensure_platform(directory=tmp_path)["started"]
    assert launches == [(17321, True)]


def test_port_identity_mismatch_is_never_reused(monkeypatch, tmp_path):
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json={"status": "ok", "service_id": "other"}))
    original = httpx.Client
    monkeypatch.setattr(launcher.httpx, "Client", lambda **kwargs: original(transport=transport))
    with pytest.raises(ValueError, match="占用"):
        launcher.probe(launcher.DEFAULT_URL, tmp_path)


def test_closing_window_keeps_service_available_until_explicit_exit(tmp_path):
    class Window:
        hidden = False
        destroyed = False

        def hide(self): self.hidden = True
        def show(self): self.hidden = False
        def restore(self): pass
        def destroy(self): self.destroyed = True

    class Tray:
        stopped = False
        def stop(self): self.stopped = True

    window = Window()
    lifecycle = DesktopLifecycle(window, tmp_path)
    lifecycle.tray = Tray()
    assert lifecycle.on_closing() is False
    assert window.hidden and not window.destroyed
    lifecycle.show()
    assert not window.hidden
    lifecycle.exit()
    assert window.destroyed and lifecycle.tray.stopped
    assert lifecycle.on_closing() is True


def test_reusing_external_server_does_not_stop_it(monkeypatch, tmp_path):
    monkeypatch.setattr("game_hub.desktop.probe", lambda *_: {"worker_running": True})
    server = EmbeddedServer(tmp_path, 17321)
    assert server.start() is False
    server.stop()
    assert server.server is None


def test_published_layout_keeps_one_data_folder_across_version_folders(monkeypatch, tmp_path):
    from game_hub import paths
    monkeypatch.delenv("GAME_HUB_DATA", raising=False)
    monkeypatch.setattr(paths.sys, "frozen", True, raising=False)
    for version in ("1.0.0", "1.1.0"):
        executable = tmp_path / "FeiyingDailyHub" / "versions" / f"GameDailyHub-v{version}" / "GameDailyHub.exe"
        monkeypatch.setattr(paths.sys, "executable", str(executable))
        assert paths.install_root() == tmp_path / "FeiyingDailyHub"
        assert paths.default_data_dir() == tmp_path / "FeiyingDailyHub" / "data"


def test_plain_window_icon_is_regenerated_when_a_release_ships_a_newer_picture(tmp_path):
    import os
    from game_hub import desktop
    path = desktop.theme_icon_file(tmp_path, 'plain')
    assert path == tmp_path / "plain-icon.ico" and path.stat().st_size > 0
    path.write_bytes(b'old icon')
    shipped = desktop.PLAIN_IMAGE.stat().st_mtime
    os.utime(path, (shipped + 60, shipped + 60))  # newer than the picture: kept
    assert desktop.theme_icon_file(tmp_path, 'plain').read_bytes() == b'old icon'
    os.utime(path, (shipped - 60, shipped - 60))  # older (made by a previous release): redrawn
    assert desktop.theme_icon_file(tmp_path, 'plain').read_bytes()[:4] == b'\x00\x00\x01\x00'
    assert desktop.theme_icon_file(tmp_path, 'feiying').name == 'hub.ico'
