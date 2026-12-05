from __future__ import annotations

import argparse
import json
import logging
import logging.handlers
import os
import sys
import threading
import time
from pathlib import Path

import uvicorn
from filelock import FileLock, Timeout

from .launcher import probe, request_show
from .paths import SOURCE_ROOT, default_data_dir, install_root

TITLE = "绯英小助手"


# uvicorn otherwise waits without limit for every open request (a UI or MCP stream) before the app's own shutdown;
# twice on 2026-12-02 quitting gave up after 45 s, the shutdown then failed and the process stayed behind.
GRACEFUL_SHUTDOWN_SECONDS = 5
# Open requests (above) plus the app's shutdown, which waits up to 35 s for the worker.
STOP_SECONDS = GRACEFUL_SHUTDOWN_SECONDS + 50


class EmbeddedServer:
    def __init__(self, directory: Path, port: int):
        self.directory = directory
        self.port = port
        self.server = None
        self.thread = None
        self.error = None

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}"

    def start(self):
        existing = probe(self.url, self.directory)
        if existing:
            if existing.get('elevated') is False:
                raise ValueError('已有普通权限的平台正在运行，请先正常退出后重新启动；不会另建执行器')
            return False
        from .app import create_app
        self.server = uvicorn.Server(uvicorn.Config(
            create_app(self.directory), host="127.0.0.1", port=self.port,
            log_config=None, access_log=False, ws="none", loop="asyncio",
            timeout_graceful_shutdown=GRACEFUL_SHUTDOWN_SECONDS,
        ))

        def serve():
            try:
                self.server.run()
            except BaseException as exc:
                self.error = exc
                logging.exception("Desktop service failed")

        self.thread = threading.Thread(target=serve, name="hub-http", daemon=True)
        self.thread.start()
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            if self.error or not self.thread.is_alive():
                raise RuntimeError("本地服务启动失败，请查看 desktop.log") from self.error
            if self.server.started and probe(self.url, self.directory):
                return True
            time.sleep(0.1)
        raise RuntimeError("本地服务启动超时，请查看 desktop.log")

    def stop(self):
        if self.server:
            self.server.should_exit = True
        if self.thread:
            self.thread.join(timeout=STOP_SECONDS)
            if self.thread.is_alive():
                logging.error("Service shutdown timed out; task recovery will be required")


class DesktopApi:
    def __init__(self):
        self._window = None
        self._lifecycle = None

    def notify(self, message: str, title: str = '绯英小助手'):
        if not isinstance(message, str) or not isinstance(title, str):
            raise ValueError('通知格式无效')
        if self._lifecycle:
            from .store import Store
            # The page shows its own copy; no Windows toast over a game being played.
            if Store(self._lifecycle.directory).driving_game():
                return
            self._lifecycle.notify(message, title)

    def select_folder(self):
        import webview
        result = self._window.create_file_dialog(webview.FileDialog.FOLDER)
        return str(result[0]) if result else None

    def select_executable(self):
        import webview
        result = self._window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=False,
                                                file_types=("Windows 程序 (*.exe)",))
        return str(result[0]) if result else None


class DesktopLifecycle:
    def __init__(self, window, directory):
        self.window = window
        self.directory = directory
        self.quitting = threading.Event()
        self.tray = None
        self._notification_lock = threading.Lock()
        self._notification_run = None

    def notify(self, message, title, run_id=None):
        from .redact import redact
        if self.quitting.is_set() or self.tray is None:
            return False
        with self._notification_lock:
            self.tray.notify(redact(message)[:250], title[:60])
            self._notification_run = run_id
        return True

    def on_notification_click(self):
        self.show()
        with self._notification_lock:
            run_id = self._notification_run
        if run_id:
            from .notifications import show_run_script
            try:
                self.window.evaluate_js(show_run_script(run_id))
            except Exception:
                logging.exception('Could not focus notification run')

    def watch_notifications(self):
        from .store import Store
        from .notifications import NotificationPump
        pump = NotificationPump(Store(self.directory), self.notify)
        while not self.quitting.wait(3):
            try:
                pump.poll()
            except Exception:
                logging.exception('Desktop notification delivery failed; will retry')

    def watch_mood(self):
        """Tray picture/tooltip for the current activity, and the window's name and icon for the saved theme."""
        from .mood import LABELS, PLAIN_LABELS, current_mood
        from .preferences import NAMES, load
        from .store import Store
        store, shown, theme_shown = Store(self.directory), None, None
        while not self.quitting.wait(3):
            try:
                mood, theme = current_mood(store), load(store)['theme']
                if (mood, theme) != shown and self.tray is not None:
                    self.tray.icon = mood_image(mood, theme=theme)
                    self.tray.title = NAMES[theme] + ' · ' + (LABELS if theme == 'feiying' else PLAIN_LABELS)[mood]
                    shown = (mood, theme)
                if theme != theme_shown:
                    self.apply_theme(theme)
                    theme_shown = theme
            except Exception:
                logging.exception('Tray mood update failed; will retry')

    def apply_theme(self, theme):
        from .preferences import NAMES
        self.window.set_title(NAMES[theme])
        # The title change reaches the UI thread asynchronously; the icon is set on the window found by it.
        for _ in range(10):
            if set_window_icon(NAMES[theme], theme_icon_file(self.directory, theme)):
                return
            time.sleep(.2)

    def watch_stop_hotkey(self):
        from .hotkey import current, label, listen, stop_all
        from .store import Store
        store = Store(self.directory)

        def pressed():
            stopped = stop_all(store)
            self.notify(('已停止：' + '、'.join(stopped) + '；平台不会再操作游戏') if stopped else '当前没有正在执行的任务',
                        '已按 ' + label(current(store)) + ' 停止')
        listen(pressed, self.quitting, lambda: current(store))

    def show(self, icon=None, item=None):
        if not self.quitting.is_set():
            self.window.show()
            self.window.restore()

    def on_closing(self):
        if self.quitting.is_set() or self.tray is None:
            return True
        self.window.hide()
        return False

    def exit(self, icon=None, item=None):
        self.quitting.set()
        if self.tray:
            self.tray.stop()
        self.window.destroy()

    def watch_show_requests(self):
        signal = self.directory / "desktop.show"
        quit_signal = self.directory / "desktop.quit"
        stamp = 0
        next_cleanup = 0
        while not self.quitting.wait(0.4):
            try:
                if time.monotonic() >= next_cleanup:
                    from .maintenance import cleanup_unused_releases
                    cleanup_unused_releases()
                    next_cleanup = time.monotonic() + 30
                if quit_signal.exists():
                    quit_signal.unlink()
                    self.exit()
                    return
                current = signal.stat().st_mtime_ns
                if current != stamp:
                    stamp = current
                    self.show()
            except OSError:
                pass


BRAND_IMAGE = SOURCE_ROOT / "assets" / "native" / "brand" / "feiying.png"
ICON_SIZES = (16, 24, 32, 48, 64, 128, 256)


PLAIN_IMAGE = BRAND_IMAGE.parent / "plain.png"


def icon_image(size=256, theme='feiying'):
    """绯英 main icon (tray-sized icons zoom toward the face so it stays legible), or the plain theme's icon."""
    from PIL import Image, ImageDraw
    if theme == 'plain':
        return Image.open(PLAIN_IMAGE).convert("RGBA").resize((size, size), Image.LANCZOS)
    try:
        full = Image.open(BRAND_IMAGE).convert("RGBA")
    except OSError:
        image = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle((0, 0, 255, 255), radius=55, fill="#142019")
        draw.polygon([(143, 33), (63, 143), (116, 143), (102, 222), (196, 103), (141, 103)], fill="#c8ec99")
        return image.resize((size, size), Image.LANCZOS)
    if size <= 32:
        side = full.width * 0.72
        cx, cy = full.width * 0.53, full.height * 0.6
        full = full.crop((round(cx - side / 2), round(cy - side / 2), round(cx + side / 2), round(cy + side / 2)))
    return full.resize((size, size), Image.LANCZOS)


def mood_image(mood, size=64, theme='feiying'):
    """Tray picture for 绯英's current activity; idle keeps the clearer main icon. The plain theme has one icon."""
    from PIL import Image
    path = BRAND_IMAGE.parent / f"mood-{mood}.png"
    if theme == 'plain' or mood == "idle" or not path.is_file():
        return icon_image(size, theme)
    return Image.open(path).convert("RGBA").resize((size, size), Image.LANCZOS)


def save_icon(path, theme='feiying'):
    frames = [icon_image(size, theme) for size in ICON_SIZES]
    frames[-1].save(path, format="ICO", sizes=[(s, s) for s in ICON_SIZES], append_images=frames[:-1])


def theme_icon_file(directory, theme):
    """The window icon for a theme: the EXE's own icon for 绯英, a generated .ico for the plain theme."""
    if theme != 'plain':
        return SOURCE_ROOT / "assets" / "hub.ico"
    path = Path(directory) / "plain-icon.ico"
    # Regenerate when a release ships a newer picture (v1.0.44 redrew it); the data directory outlives releases.
    if not path.is_file() or path.stat().st_mtime < PLAIN_IMAGE.stat().st_mtime:
        save_icon(path, 'plain')
    return path


def set_window_icon(title, path):
    """Swap the running window's title-bar/taskbar icon (the EXE file icon itself is fixed at build time)."""
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.FindWindowW.restype = wintypes.HWND
    user32.LoadImageW.restype = wintypes.HANDLE
    user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    hwnd = user32.FindWindowW(None, title)
    if not hwnd:
        return False
    for which, size in ((1, 0), (0, 16)):  # ICON_BIG (default size), ICON_SMALL
        icon = user32.LoadImageW(None, str(path), 1, size, size, 0x0010 | (0x0040 if not size else 0))
        if icon:
            user32.SendMessageW(hwnd, 0x0080, which, icon)  # WM_SETICON
    return True


def setup_logging(directory):
    handler = logging.handlers.RotatingFileHandler(directory / "desktop.log", maxBytes=2_000_000,
                                                   backupCount=2, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")


def native_error(message):
    if os.name == "nt":
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, message, "绯英小助手", 0x10)


def startup_hint(exc):
    if "Python.Runtime" not in str(exc):
        return ""
    root = install_root()
    return ("Windows 阻止了加载程序组件（下载的压缩包没有“解除锁定”）。请退出后在 PowerShell 运行：\n"
            f"Get-ChildItem -Recurse '{root}' | Unblock-File\n"
            "或删除文件夹，右键 zip → 属性 → 勾选“解除锁定”后重新解压。"
            "仍然失败请确认已安装 .NET Framework 4.7.2 或更高版本。\n\n")


def main():
    parser = argparse.ArgumentParser(description="绯英小助手 desktop client")
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument("--port", type=int, default=17321)
    parser.add_argument("--background", action="store_true")
    parser.add_argument("--smoke-result", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    directory = (args.data_dir or default_data_dir()).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    setup_logging(directory)
    lock = FileLock(str(directory / "desktop.lock"), timeout=0)
    try:
        lock.acquire()
    except Timeout:
        from .autostart import MARKER
        (directory / MARKER).unlink(missing_ok=True)  # already running: a login start queues nothing
        if not args.background:
            request_show(directory)
        return
    from . import autostart
    if autostart.consume_marker(directory):
        # Windows login started us (autostart.cmd): only this start may queue the chosen dailies.
        from .store import Store
        logging.info("Login start; auto-run %s", autostart.arm(Store(directory)) or "off")
    if getattr(sys, "frozen", False):
        from .release_layout import unblock
        try:
            if count := unblock(Path(sys.executable).parent):
                logging.info("Removed the downloaded-file mark from %d release files", count)
        except OSError:
            logging.warning("Could not remove the downloaded-file mark from release files", exc_info=True)
    server = EmbeddedServer(directory, args.port)
    lifecycle = None
    try:
        for stale_signal in ("desktop.show", "desktop.quit"):
            (directory / stale_signal).unlink(missing_ok=True)
        server.start()
        import pystray
        import webview

        webview.settings["ALLOW_FILE_URLS"] = False
        api = DesktopApi()
        # An existing WebView profile can retain a previous release's HTML.
        # A fresh document URL also escapes caches created before no-store.
        from .preferences import NAMES, load as load_preferences
        from .store import Store
        theme = load_preferences(Store(directory))['theme']
        window = webview.create_window(NAMES[theme], server.url + '/?desktop_session=' + str(time.time_ns()), js_api=api, width=1280, height=860,
                                       min_size=(900, 660), background_color="#101614", text_select=True,
                                       hidden=args.background or bool(args.smoke_result))
        api._window = window
        lifecycle = DesktopLifecycle(window, directory)
        api._lifecycle = lifecycle
        window.events.closing += lifecycle.on_closing
        from .notifications import clickable_tray_class
        tray = clickable_tray_class(pystray.Icon)("GameDailyHub", icon_image(64, theme), NAMES[theme], menu=pystray.Menu(
            pystray.MenuItem("打开管理台", lifecycle.show, default=True),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("退出客户端并停止平台", lifecycle.exit),
        ))
        lifecycle.tray = tray
        tray.notification_click = lifecycle.on_notification_click
        tray.run_detached()
        threading.Thread(target=lifecycle.watch_notifications, name='hub-notifications', daemon=True).start()
        threading.Thread(target=lifecycle.watch_mood, name='hub-tray-mood', daemon=True).start()
        threading.Thread(target=lifecycle.watch_stop_hotkey, name='hub-stop-hotkey', daemon=True).start()
        threading.Thread(target=lifecycle.watch_show_requests, name="hub-window-signals", daemon=True).start()
        smoke_once = threading.Event()

        def smoke():
            (directory / "desktop.json").write_text(json.dumps({"pid": os.getpid(), "port": args.port, "ready": True}), encoding="utf-8")
            if not args.smoke_result or smoke_once.is_set():
                return
            smoke_once.set()
            try:
                # Wait for Vue's initial API requests, without submitting tasks.
                deadline = time.monotonic() + 15
                text = ""
                while time.monotonic() < deadline:
                    text = window.evaluate_js("document.body.innerText")
                    if "执行器在线" in text:
                        break
                    time.sleep(0.2)
                hidden_to_tray = lifecycle.on_closing() is False
                notified = lifecycle.notify('这是通知功能自检，未执行任何游戏任务。', '绯英小助手 · 通知自检')
                # Exercise the installed Windows click callback without stealing
                # foreground from the user's game during this isolated probe.
                clicked = []
                original_show = lifecycle.show
                try:
                    lifecycle.show = lambda *args:clicked.append(True)
                    tray._on_notify(0, 0x405)
                finally:
                    lifecycle.show = original_show
                health = probe(server.url, directory)
                result = {"ok": ("绯英小助手" in text or "游戏日常小助手" in text) and "执行器在线" in text,
                          "title": window.evaluate_js("document.title"), "rendered": "保存配置" in text and "任务" in text,
                          "close_hides_to_tray": hidden_to_tray, "worker_running_after_hide": health["worker_running"],
                          "native_window": str(type(window.native)), "tasks_submitted": 0,
                          "windows_notification_called": notified is True, "notification_click_routed": bool(clicked)}
                args.smoke_result.parent.mkdir(parents=True, exist_ok=True)
                args.smoke_result.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
            except Exception as exc:
                args.smoke_result.write_text(json.dumps({"ok": False, "error": str(exc)}), encoding="utf-8")
                logging.exception("Desktop smoke failed")
            finally:
                lifecycle.exit()

        window.events.loaded += smoke
        logging.info("Desktop started, data=%s, background=%s", directory, args.background)
        webview.start(gui="edgechromium", debug=False, private_mode=False, storage_path=str(directory / "webview"),
                      icon=str(theme_icon_file(directory, theme)))
    except Exception as exc:
        logging.exception("Desktop startup failed")
        if args.smoke_result:
            args.smoke_result.parent.mkdir(parents=True, exist_ok=True)
            args.smoke_result.write_text(json.dumps({"ok": False, "error": str(exc)}), encoding="utf-8")
        elif not args.background:
            native_error(f"客户端启动失败：{exc}\n\n{startup_hint(exc)}日志：{directory / 'desktop.log'}")
    finally:
        if lifecycle:
            lifecycle.quitting.set()
            if lifecycle.tray:
                lifecycle.tray.stop()
        server.stop()
        (directory / "desktop.json").unlink(missing_ok=True)
        lock.release()
