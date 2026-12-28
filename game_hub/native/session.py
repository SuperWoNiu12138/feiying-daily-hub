from __future__ import annotations

import ctypes
import os
import re
import threading
import time
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path

import psutil


ASSETS = Path(__file__).resolve().parents[2] / "assets" / "native"


# The user took the window when they pressed a key or moved the mouse (Alt+Tab, a click elsewhere) within
# this many seconds before the loss was noticed, or since a regain less than USER_TAKEOVER_SECONDS ago:
# pause and never grab the window again (user, 2026-11-05: Alt+Tab out must not be fought).
USER_INPUT_RECENT_SECONDS = 10
USER_TAKEOVER_SECONDS = 30
# Without user input a loss is a program's window (startup apps at login, update pop-ups): regain, but
# at most this many times per run (user, 2026-11-05: 加一个次数限制).
PROGRAM_REGAIN_LIMIT = 5
# Our own clicks/keys may count as input in GetLastInputInfo; input this close after ours is ours.
OWN_INPUT_MARGIN = .5
# A screenshot or recognition this slow is written to read-timings.jsonl with how busy the PC was (2026-12-08: two
# OCR timeouts after boot could not be told apart from a stuck engine). Only recorded; nothing else changes.
SLOW_READ_SECONDS = 3
_TIMING_LOCK = threading.Lock()


def timing_stats(values):
    ordered = sorted(values)
    return {'count': len(ordered), 'median': round(ordered[len(ordered) // 2], 2),
            'p95': round(ordered[min(len(ordered) - 1, int(len(ordered) * .95))], 2), 'max': round(ordered[-1], 2)}


def process_cpu_times():
    """{pid: (name, user + kernel time in 100 ns)} of every process from one NtQuerySystemInformation call: psutil
    opens each process instead, about 5 ms apiece here (2.8 s for 500 processes)."""
    import struct
    ntdll = ctypes.WinDLL('ntdll')
    size = 1 << 20
    while True:
        buffer = ctypes.create_string_buffer(size)
        needed = ctypes.c_ulong()
        status = ntdll.NtQuerySystemInformation(5, buffer, size, ctypes.byref(needed)) & 0xFFFFFFFF
        if status == 0xC0000004:  # STATUS_INFO_LENGTH_MISMATCH: the process list grew
            size = max(size * 2, needed.value + (1 << 16))
            continue
        if status:
            raise OSError(f'NtQuerySystemInformation 0x{status:08X}')
        break
    base, raw, times, offset = ctypes.addressof(buffer), buffer.raw, {}, 0
    while True:  # SYSTEM_PROCESS_INFORMATION, x64 layout
        following, = struct.unpack_from('<I', raw, offset)
        user, kernel = struct.unpack_from('<qq', raw, offset + 40)
        length, = struct.unpack_from('<H', raw, offset + 56)
        pointer, = struct.unpack_from('<Q', raw, offset + 64)
        pid, = struct.unpack_from('<Q', raw, offset + 80)
        if pid and pointer:
            times[pid] = (raw[pointer - base:pointer - base + length].decode('utf-16-le', 'replace'), user + kernel)
        if not following:
            return times
        offset += following


def machine_load(sample_seconds=.5):
    """How busy the PC is: whole-PC CPU and memory use, and the processes using the most CPU over a short sample
    (percent of the whole PC)."""
    psutil.cpu_percent(None)
    before, start = process_cpu_times(), time.perf_counter()
    time.sleep(sample_seconds)
    after, elapsed = process_cpu_times(), time.perf_counter() - start
    cpu = psutil.cpu_percent(None)
    capacity = max(elapsed, 1e-3) * 1e7 * (psutil.cpu_count() or 1)
    busy = sorted(((spent - before[pid][1]) / capacity * 100, name) for pid, (name, spent) in after.items()
                  if pid in before and before[pid][0] == name)
    return {'cpu_percent': cpu, 'memory_percent': psutil.virtual_memory().percent,
            'top_cpu': [{'name': name, 'percent': round(share, 1)} for share, name in reversed(busy[-5:])
                        if share >= 1]}


def last_input_time():
    """time.monotonic() of the last keyboard/mouse input in this Windows session, or None."""
    try:
        class LASTINPUTINFO(ctypes.Structure):
            _fields_ = [('cbSize', wintypes.UINT), ('dwTime', wintypes.DWORD)]
        info = LASTINPUTINFO(ctypes.sizeof(LASTINPUTINFO), 0)
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
            return None
        idle = (ctypes.windll.kernel32.GetTickCount() - info.dwTime) & 0xFFFFFFFF
    except Exception:
        return None
    return time.monotonic() - idle / 1000


# Recognition is calibrated on 1920x1080 frames. MaaFramework rescales every capture to 1920 wide, so any
# exact 16:9 client lines up; smaller clients are enlarged and blur thin borders and small text. Offline replay
# of historical frames shrunk to lower resolutions (2026-10-27): 1366x768 and 1600x900 read 167/174 StarRail relics
# like the original, 1280x720 only 66/174 (the rest fall to manual review).
MIN_CLIENT_WIDTH = 1366


def resolution_problem(raw, image):
    """A user-facing reason the game client cannot be recognized reliably, or None."""
    width, height = raw
    size = f'{width}×{height}' if width and height else f'{image.shape[1]}×{image.shape[0]}'
    if image.shape[:2] != (1080, 1920):
        return (f'游戏画面是 {size}，不是 16:9，按钮和装备位置会对不上。请在游戏设置里改成 1920×1080 '
                '（或 2560×1440 等 16:9 分辨率）；窗口模式下窗口不要超出屏幕')
    if width and width < MIN_CLIENT_WIDTH:
        return (f'游戏分辨率 {size} 太低，文字放大后会模糊、识别不可靠。请在游戏设置里改成 1920×1080 '
                '（或更高的 16:9 分辨率）')
    return None


def read_image(path):
    """cv2.imread cannot open a non-ASCII path on Windows (an install folder named in Chinese) and silently
    returns None, which made every template check fail; decode the bytes instead."""
    import cv2
    import numpy as np
    try:
        data = np.fromfile(str(path), dtype=np.uint8)
    except OSError:
        return None
    return cv2.imdecode(data, cv2.IMREAD_COLOR) if data.size else None


class Attention(ValueError):
    pass


class WindowTaken(Attention):
    """The user's own input took the game window. The only failure of an ordinary daily item that still pauses for
    the user; every other one is skipped (user, 2026-12-05)."""


class WindowContested(Attention):
    """Another program took the game window again and again with nobody at the PC: the item is skipped like any stuck
    one (user, 2026-12-28; before, run db732fb2 waited 30 minutes twice and dropped its last four items)."""


class Timeout(Attention):
    """A screenshot or recognition job did not return in time (Session.wait); Session.read reads once more."""


class Unreadable(Attention):
    """One shown equipment item could not be read reliably while its place in the reward list is known.

    Settlement may leave such an item as it is and go on (skip_unreadable_equipment); everywhere else it is an
    ordinary Attention. name/slot are what was read with certainty, '' when unknown."""

    def __init__(self, message, *, name='', slot=''):
        super().__init__(message)
        self.name, self.slot = name, slot


class Unavailable(Exception):
    """The game positively shows there is nothing to do for this item now (e.g. a pass season that has ended).
    The item is reported as not run, never as a failure and never as completed."""


# Recognition was calibrated on FramePool (Windows Graphics Capture) frames, so it goes first. MaaFramework
# test-captures while connecting, and that capture fails on some systems (graphics driver, Windows build) although
# the window is fine; PrintWindow captures the same composited client area, then BitBlt of the window's own DC
# (MaaFramework "GDI"), which many GPU-rendered games answer with a black frame that still "connects" -- so a black
# BitBlt frame counts as a failure. ScreenDC and desktop duplication are never used: they pull the window to the
# foreground first, which read-only checks and equipment assist must never do.
CAPTURE_METHODS = ('FramePool', 'PrintWindow', 'GDI')
CAPTURE_NAMES = {'FramePool': 'Windows 图形捕获', 'PrintWindow': 'PrintWindow', 'GDI': 'BitBlt'}


def connect_window(hwnd, directory, wait, factory=None, log_dir=None, methods=CAPTURE_METHODS):
    """Connect a controller to the game window, falling back through CAPTURE_METHODS. Only when every method
    fails is the connect retried with MaaFramework's own log on (debug/maafw.log in the run folder), so the
    diagnostics bundle names the failing step. MaaFramework (5.14.3) cannot close its log file again once
    opened (an empty log dir keeps writing to it), so normal runs must never turn it on."""
    if factory is None:
        from maa.controller import Win32Controller
        from maa.define import MaaWin32InputMethodEnum, MaaWin32ScreencapMethodEnum

        def factory(method):
            return Win32Controller(hwnd, MaaWin32ScreencapMethodEnum[method],
                                   MaaWin32InputMethodEnum.Seize, MaaWin32InputMethodEnum.Seize)
    if log_dir is None:
        from maa.tasker import Tasker
        log_dir = Tasker.set_log_dir
    for attempt in range(2):
        if attempt:
            log_dir(Path(directory) / 'debug')
        for method in methods:
            controller = factory(method)
            controller.set_screenshot_target_long_side(1920)
            if wait(controller.post_connection()).succeeded and not (method == 'GDI' and black(controller, wait)):
                return controller, method
    if len(methods) == 1:
        raise Attention(f'无法用 {CAPTURE_NAMES[methods[0]]} 截取游戏窗口画面。请在「游戏与窗口」里把截图方式改回'
                        '「自动」或换一种再试；失败细节已记录，可导出诊断包反馈')
    raise Attention('无法截取游戏窗口画面：' + '、'.join(CAPTURE_NAMES[m] for m in methods) + ' 都失败了。'
                    '可尝试重启游戏、关闭 HDR 或游戏内覆盖层后再试；失败细节已记录，可导出诊断包反馈')


def black(controller, wait):
    job = wait(controller.post_screencap())
    image = job.get() if job.succeeded else None
    return image is None or image.size == 0 or image.max() < 8


class Cancelled(Exception):
    pass


@dataclass(frozen=True)
class Word:
    text: str
    box: tuple[int, int, int, int]
    score: float = 1.0


def windows():
    from maa.toolkit import Toolkit
    return Toolkit.find_desktop_windows()


def window_pid(hwnd):
    pid = wintypes.DWORD()
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def visible(hwnd):
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    return bool(user32.IsWindowVisible(hwnd))


def is_hung_window(hwnd):
    """Windows' own verdict that a window stopped answering; sends the window nothing."""
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.IsHungAppWindow.argtypes = [wintypes.HWND]
    return bool(user32.IsHungAppWindow(hwnd))


def game_windows(game_path, title=None, include_hidden=False):
    """Read window ownership; never focuses, launches, captures or sends input."""
    target = Path(game_path).resolve()
    matches = []
    inaccessible = False
    for window in windows():
        if not window.window_name.strip() or (title is not None and window.window_name != title):
            continue
        if not include_hidden and not visible(window.hwnd):
            continue
        try:
            pid = window_pid(window.hwnd)
            if pid and Path(psutil.Process(pid).exe()).resolve() == target:
                matches.append((window, pid))
        except (psutil.Error, OSError):
            inaccessible = True
    return matches, inaccessible


def detect_game_windows(game_path):
    path = Path(game_path)
    if not path.is_file() or path.suffix.lower() != '.exe':
        raise ValueError('请先选择实际游戏本体 EXE，再识别窗口')
    matches, inaccessible = game_windows(game_path)
    return {'windows': [{'title': w.window_name, 'pid': pid} for w, pid in matches],
            'message': ('已找到游戏窗口，请选择。' if matches else
                        '未找到该游戏的窗口，请先打开游戏；若游戏已打开，请检查平台和游戏的权限。' if inaccessible else
                        '未找到该游戏的窗口，请先打开游戏，再点击识别窗口。')}


class Session:
    def __init__(self, config, directory, stopping, readonly=False, attach_only=False):
        from maa.resource import Resource
        from maa.tasker import Tasker
        from maa.toolkit import Toolkit
        self.stopping, self.readonly = stopping, readonly
        self.deadline = time.monotonic() + config.timeout_seconds
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        matches, _ = game_windows(config.game_path, config.window_title or None)
        launched = False
        if not matches and not readonly and not attach_only:
            from ..external_process import popen as popen_external
            path = Path(config.game_path).resolve()
            if not path.is_file() or path.suffix.lower() != '.exe':
                raise Attention('保存的游戏程序路径无效')
            # A changed/localized title may still belong to the selected EXE.
            matches, _ = game_windows(path)
            if not matches:
                launched = True
                try:
                    popen_external([str(path)], cwd=str(path.parent))
                except OSError as exc:
                    if getattr(exc, 'winerror', None) != 740:
                        raise Attention('游戏启动失败：' + str(exc)) from exc
                    from ..elevation import launch_elevated
                    launch_elevated([str(path)], path.parent)
                until = min(self.deadline, time.monotonic() + 180)
                while not matches and time.monotonic() < until:
                    self.check()
                    time.sleep(.5)
                    matches, _ = game_windows(path)
        if len(matches) != 1:
            raise Attention("没有找到唯一的游戏窗口，请启动游戏后在配置中重新识别窗口")
        self.hwnd, self.pid = matches[0][0].hwnd, matches[0][1]
        if Path(psutil.Process(self.pid).exe()).resolve() != Path(config.game_path).resolve():
            raise Attention("窗口所属程序与保存的游戏路径不一致")
        Toolkit.init_option(self.directory, {"logging": False, "save_draw": False})
        self.resource = Resource()
        if not self.wait(self.resource.post_bundle(ASSETS)).succeeded:
            raise Attention("独立 OCR 资源加载失败")
        chosen = getattr(config, 'capture_method', 'auto')
        self.controller, self.capture_method = connect_window(
            self.hwnd, self.directory, self.wait, methods=CAPTURE_METHODS if chosen == 'auto' else (chosen,))
        self.tasker = Tasker()
        self.tasker.bind(self.resource, self.controller)
        self.image = None
        if not readonly:  # Read-only checks and equipment assist meet the same rule on their first read.
            self.check_resolution(settle_seconds=60 if launched else 0)

    def check_resolution(self, settle_seconds=0):
        """Before any input: refuse a client that recognition cannot line up with. A game this task just
        launched may show a differently sized splash window first, so give it time to settle."""
        until = time.monotonic() + settle_seconds
        while True:
            job = self.wait(self.controller.post_screencap())
            image = job.get() if job.succeeded else None
            if image is None or image.size == 0:
                problem = "游戏截屏失败"
            else:
                problem = resolution_problem(self.controller.resolution, image)
            if not problem:
                return
            if time.monotonic() >= until:
                raise Attention(problem)
            self.check()
            time.sleep(1)

    def check(self, input_action=False):
        if self.stopping():
            raise Cancelled()
        if time.monotonic() >= self.deadline:
            raise Attention("任务超过配置时限，已停止")
        if input_action or getattr(self, '_left_held', False):
            if self.readonly:
                raise Attention("只读检测不能发送输入")
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            user32.GetForegroundWindow.restype = wintypes.HWND
            if window_pid(self.hwnd) != self.pid:
                raise Attention('游戏窗口所属进程已变化，未切换窗口或继续输入')
            if user32.GetForegroundWindow() != self.hwnd:
                if getattr(self,'_focusing',False):
                    raise Attention('游戏窗口不在前台，自动切回未成功，已停止输入')
                # Release any held attack before changing input ownership.
                # Ordinary jobs regain their own game; passive assist overrides
                # check/focus and never uses this recovery policy.
                self.release_left()
                self._regain()
                if user32.GetForegroundWindow() != self.hwnd:
                    raise Attention('游戏窗口不在前台，自动切回未成功，已停止输入')
            else:
                self._handoff = False

    def wait(self, job):
        deadline = time.monotonic() + 20
        while not job.done:
            try:
                self.check()
                if time.monotonic() > deadline:
                    raise Timeout("截屏或识别超时")
            except (Attention, Cancelled):
                if hasattr(self, "tasker"):
                    self.tasker.post_stop()
                raise
            time.sleep(0.05)
        return job

    def _sent(self):
        """Record our own input, so GetLastInputInfo can tell it from the user's."""
        self._own_input_at = time.monotonic()

    def user_input_since(self, moment):
        """Did the user press a key or move the mouse after `moment`? Unknown counts as yes."""
        last = last_input_time()
        if last is None:
            return True
        own = getattr(self, '_own_input_at', None)
        return last > moment and (own is None or last > own + OWN_INPUT_MARGIN)

    def _regain(self):
        """Bring the game back after it lost the foreground, unless the user's own keyboard or mouse input
        took it (pause instead of fighting them for the window). Without user input another program took
        it: regain, at most PROGRAM_REGAIN_LIMIT times per run."""
        now = time.monotonic()
        last = getattr(self, '_regained_at', None)
        thief = self.foreground_note()
        # The platform's own window in front before the game has been, after the user started the run or
        # answered a pause there: that click handed the game the turn (friend 2026-11-11: continue/skip
        # paused the next item again at once). Not a takeover and not another program.
        handoff = getattr(self, '_handoff', True) and self.platform_in_front()
        user = not handoff and (self.user_input_since(now - USER_INPUT_RECENT_SECONDS) or
                (last is not None and now - last < USER_TAKEOVER_SECONDS and self.user_input_since(last)))
        program = getattr(self, '_program_regains', 0) + (0 if user or handoff else 1)
        self._program_regains = program
        self._note_focus(thief, user)
        if user or program > PROGRAM_REGAIN_LIMIT:
            self.release_left()
            if user:
                raise WindowTaken('你在操作其他窗口，已暂停并且不再抢前台；处理好后在平台选择继续、跳过或停止' + thief)
            raise WindowContested(f'其他程序反复抢走游戏窗口（{PROGRAM_REGAIN_LIMIT} 次）' + thief)
        self._regained_at = now
        self.focus()

    def _note_focus(self, thief, user):
        """Evidence of who took the foreground: data/native-runs/<run>/focus-events.jsonl."""
        try:
            import json
            from datetime import datetime
            with open(self.directory / 'focus-events.jsonl', 'a', encoding='utf-8') as sink:
                sink.write(json.dumps({'at': datetime.now().isoformat(timespec='seconds'), 'foreground': thief,
                                       'user_input': user, **self.window_details()}, ensure_ascii=False) + '\n')
        except Exception:
            pass

    def window_details(self):
        """Whether the game is already in front again, and whose window lies under the mouse: a click that lands on
        another program's window hands it the foreground (2026-12-28 run db732fb2: a loss at every held attack)."""
        try:
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            user32.GetForegroundWindow.restype = user32.WindowFromPoint.restype = wintypes.HWND
            user32.WindowFromPoint.argtypes = [wintypes.POINT]
            point = wintypes.POINT()
            user32.GetCursorPos(ctypes.byref(point))
            under = user32.WindowFromPoint(point)
            return {'game_in_front_again': user32.GetForegroundWindow() == self.hwnd,
                    'under_mouse': psutil.Process(window_pid(under)).name() if under else None}
        except Exception:
            return {}

    def reset_regain(self):
        """The user chose to continue or skip: the next foreground loss is again treated as accidental."""
        self._regained_at = None
        self._program_regains = 0
        self._handoff = True

    def platform_in_front(self):
        """Is the foreground window one of this platform's own (same executable as this process)?"""
        try:
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            user32.GetForegroundWindow.restype = wintypes.HWND
            hwnd = user32.GetForegroundWindow()
            if not hwnd:
                return False
            pid = window_pid(hwnd)
            return pid == os.getpid() or os.path.normcase(psutil.Process(pid).exe()) == os.path.normcase(psutil.Process().exe())
        except Exception:
            return False

    def focus(self):
        if self.readonly:
            return
        if getattr(self,'_focusing',False):
            raise Attention('游戏窗口不在前台，自动切回未成功，已停止输入')
        self._focusing=True
        try:
            # Windows can briefly refuse a foreground change (e.g. while the
            # user clicks another window); retry a few times before giving up.
            for attempt in range(3):
                try:
                    self._focus_window()
                    return
                except Attention as exc:
                    if '不在前台' not in str(exc):
                        raise
                    if attempt == 2:
                        raise Attention(str(exc) + self.foreground_note()) from None
                    time.sleep(.6)
        finally:
            self._focusing=False

    def foreground_note(self):
        """Name the window that holds the foreground, to make focus failures diagnosable."""
        try:
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            user32.GetForegroundWindow.restype = wintypes.HWND
            hwnd = user32.GetForegroundWindow()
            if not hwnd:
                return '（当前前台：无）'
            pid = window_pid(hwnd)
            buffer = ctypes.create_unicode_buffer(120)
            user32.GetWindowTextW(hwnd, buffer, 120)
            return f'（当前前台：{psutil.Process(pid).name()}「{buffer.value}」）'
        except Exception:
            return ''

    def _focus_window(self):
        self.check()
        if window_pid(self.hwnd) != self.pid:
            raise Attention('游戏窗口所属进程已变化，未切换窗口')
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.SetForegroundWindow.argtypes = [wintypes.HWND]
        user32.GetForegroundWindow.restype = wintypes.HWND
        user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
        user32.BringWindowToTop.argtypes = [wintypes.HWND]
        kernel32.GetCurrentThreadId.restype = wintypes.DWORD
        user32.ShowWindow(self.hwnd, 9)
        user32.SetForegroundWindow(self.hwnd)
        if user32.GetForegroundWindow() != self.hwnd:
            # A background worker may not initially own the foreground input
            # queue. Temporarily join it without changing system settings.
            foreground = user32.GetForegroundWindow()
            foreground_thread = user32.GetWindowThreadProcessId(foreground, None) if foreground else 0
            own_thread = kernel32.GetCurrentThreadId()
            attached = bool(foreground_thread and foreground_thread != own_thread and
                            user32.AttachThreadInput(own_thread, foreground_thread, True))
            try:
                if attached:
                    user32.BringWindowToTop(self.hwnd)
                    user32.SetForegroundWindow(self.hwnd)
            finally:
                if attached:
                    user32.AttachThreadInput(own_thread, foreground_thread, False)
        if user32.GetForegroundWindow() != self.hwnd:
            user32.SwitchToThisWindow.argtypes = [wintypes.HWND, wintypes.BOOL]
            user32.SwitchToThisWindow(self.hwnd, True)
        self.sleep(.15)
        # Window animations can delay the foreground change slightly.
        settle = time.monotonic() + 1.0
        while user32.GetForegroundWindow() != self.hwnd and time.monotonic() < settle:
            self.sleep(.1)
        self.check(input_action=True)

    def sleep(self, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.check()
            time.sleep(min(0.1, max(0, end - time.monotonic())))

    def recognize(self, algorithm, parameters):
        try:
            result = self._timed(algorithm, lambda: self.wait(
                self.tasker.post_recognition(algorithm, parameters, self.image))).get()
        except Timeout as exc:
            raise Timeout("识别超时") from exc
        return [node.recognition for node in result.nodes if node.recognition] if result else []

    def read(self):
        """Screenshot and whole-screen OCR. A job that does not return in time is stopped and the screen read once
        more, without input (2026-11-24: one OCR job hung 20 s at a StarRail battle start, the same frame reads in
        0.1 s offline); a second timeout pauses the item as before."""
        try:
            return self._read()
        except Timeout as first:
            if not self._engine_stopped():
                raise
            self.reread_note = f'{first}，未输入，重读一次'
            try:
                return self._read()
            except Timeout as second:
                raise Attention(f'{second}（重读一次仍超时）') from second

    def _engine_stopped(self):
        """Wait (at most 10 s) until the engine confirms the timed-out job is stopped, so a new one can run."""
        job = self.tasker.post_stop()
        deadline = time.monotonic() + 10
        while not job.done:
            self.check()
            if time.monotonic() > deadline:
                return False
            time.sleep(0.05)
        return True

    def _read(self):
        from maa.pipeline import JOCR
        self.check()
        if not self.readonly:
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            user32.GetForegroundWindow.restype = wintypes.HWND
            if user32.GetForegroundWindow() != self.hwnd:
                self._regain()
        try:
            job = self._timed('screencap', lambda: self.wait(self.controller.post_screencap()))
        except Timeout as exc:
            raise Timeout("截屏超时") from exc
        if not job.succeeded:
            raise Attention("游戏截屏失败")
        self.image = job.get()
        if self.image is None or self.image.size == 0:
            raise Attention("游戏截屏为空")
        problem = resolution_problem(self.controller.resolution, self.image)
        if problem:  # The window was resized after the task started.
            raise Attention(problem)
        words = []
        for reco in self.recognize("OCR", JOCR(threshold=0.8)):
            for result in reco.all_results:
                if hasattr(result, "text"):
                    words.append(Word(result.text, tuple(result.box), result.score))
        self.last_words = words
        return words

    def template(self, name, region=None, threshold=.9):
        from maa.pipeline import JTemplateMatch
        found = []
        parameters = JTemplateMatch(template=[name + ".png"], threshold=[threshold])
        if region:
            parameters.roi = (region[0], region[1], region[2]-region[0], region[3]-region[1])
        for reco in self.recognize("TemplateMatch", parameters):
            found.extend(Word(name, tuple(r.box), r.score) for r in reco.filtered_results)
        return found

    def ocr_region(self, region, threshold=.95):
        """Recognize a tightly bounded field in the last captured image."""
        from maa.pipeline import JOCR
        x1,y1,x2,y2=region
        words=[]
        for reco in self.recognize('OCR', JOCR(roi=(x1,y1,x2-x1,y2-y1),only_rec=True,threshold=threshold)):
            for result in reco.all_results:
                if hasattr(result,'text'):
                    words.append(Word(result.text,tuple(result.box),result.score))
        return words

    def swipe(self, start, end, duration=500):
        self.check(input_action=True)
        job = self.wait(self.controller.post_swipe(*start, *end, duration))
        self._sent()
        if not job.succeeded:
            raise Attention('游戏未接受滑动')
        self.sleep(.65)

    def white_symbol(self, name, region, threshold=.85):
        """Match a white HUD silhouette without depending on moving scenery."""
        import cv2
        import numpy as np
        source = read_image(ASSETS/'image'/(name+'.png'))
        if self.image is None or source is None:
            return []
        def white(a):
            return ((a.min(axis=2)>160) & (a.max(axis=2).astype(int)-a.min(axis=2)<40)).astype(np.uint8)*255
        x1,y1,x2,y2=region
        crop=self.image[y1:y2,x1:x2]
        if crop.shape[0]<source.shape[0] or crop.shape[1]<source.shape[1]:
            return []
        values=cv2.matchTemplate(white(crop),white(source),cv2.TM_CCOEFF_NORMED)
        _,score,_,(x,y)=cv2.minMaxLoc(values)
        return [Word(name,(x1+x,y1+y,source.shape[1],source.shape[0]),score)] if score>=threshold else []

    def outline_symbol(self, name, region, threshold=.8):
        """Match a thin translucent outline by its local contrast only.

        Phone themes tint the icon and the scenery behind it; subtracting a
        blurred copy keeps the strokes and drops the theme colour."""
        import cv2
        import numpy as np
        source = read_image(ASSETS/'image'/(name+'.png'))
        if self.image is None or source is None:
            return []
        def strokes(a):
            gray=cv2.cvtColor(a,cv2.COLOR_BGR2GRAY).astype(np.float32)
            return gray-cv2.GaussianBlur(gray,(0,0),4)
        x1,y1,x2,y2=region
        crop=self.image[y1:y2,x1:x2]
        if crop.shape[0]<source.shape[0] or crop.shape[1]<source.shape[1]:
            return []
        values=cv2.matchTemplate(strokes(crop),strokes(source),cv2.TM_CCOEFF_NORMED)
        _,score,_,(x,y)=cv2.minMaxLoc(values)
        return [Word(name,(x1+x,y1+y,source.shape[1],source.shape[0]),score)] if score>=threshold else []

    def hold_key(self, code, seconds):
        self.check(input_action=True)
        job = self.wait(self.controller.post_key_down(code))
        self._sent()
        if not job.succeeded:
            raise Attention('游戏未接受按键')
        try:
            self.sleep(seconds)
        finally:
            # Always release even if cancelled/focus changes during movement.
            self.controller.post_key_up(code).wait()
            self._sent()

    def release_left(self):
        if not getattr(self, '_left_held', False):
            return
        job = self.controller.post_touch_up(0)
        until = time.monotonic() + 5
        while not job.done:
            if time.monotonic() >= until:
                raise Attention('左键释放未确认，已停止任务，请立即手动松开左键并核对游戏')
            time.sleep(.02)
        self._sent()
        if not job.succeeded:
            raise Attention('游戏未确认释放左键，请手动松开左键后再继续')
        self._left_held = False

    def press_left(self, x, y):
        self.check(input_action=True)
        if getattr(self, '_left_held', False):
            raise Attention('左键已处于按住状态，未重复按下')
        self._left_held = True
        try:
            job = self.wait(self.controller.post_touch_down(x, y, 0))
            self._sent()
            if not job.succeeded:
                raise Attention('游戏未确认按住左键，未继续战斗输入')
        except BaseException:
            self.release_left()
            raise

    def click(self, word):
        self.check(input_action=True)
        x, y, w, h = word.box
        job = self.wait(self.controller.post_click(x + w // 2, y + h // 2))
        self._sent()
        if not job.succeeded:
            raise Attention("游戏未接受点击")
        self.sleep(0.65)

    def tap(self, x, y):
        """One battle click with no settle pause; the caller paces repeated taps."""
        self.check(input_action=True)
        job = self.wait(self.controller.post_click(x, y))
        self._sent()
        if not job.succeeded:
            raise Attention("游戏未接受点击")

    def tap_key(self, code):
        """One battle key press with no settle pause; the caller paces repeated presses."""
        self.check(input_action=True)
        job = self.wait(self.controller.post_click_key(code))
        self._sent()
        if not job.succeeded:
            raise Attention("游戏未接受按键")

    def key(self, code):
        self.check(input_action=True)
        job = self.wait(self.controller.post_click_key(code))
        self._sent()
        if not job.succeeded:
            raise Attention("游戏未接受按键")
        self.sleep(0.65)

    def evidence(self, name="attention"):
        name = getattr(self, 'evidence_prefix', '') + name
        if self.image is not None:
            from PIL import Image
            Image.fromarray(self.image[:, :, ::-1]).save(self.directory / (name + ".png"))
            if hasattr(self, 'last_words'):
                import json
                from dataclasses import asdict
                (self.directory/(name+'.json')).write_text(
                    json.dumps([asdict(w) for w in self.last_words], ensure_ascii=False, indent=2), encoding='utf-8')

    def _timed(self, stage, run):
        start = time.monotonic()
        timed_out = False
        try:
            return run()
        except Timeout:
            timed_out = True
            raise
        finally:
            self._note_timing(stage, time.monotonic() - start, timed_out)

    def _note_timing(self, stage, seconds, timed_out=False):
        """Every duration is kept for the session's summary; a slow or timed-out one is written to
        data/native-runs/<run>/read-timings.jsonl (exported with diagnostics) with the PC's load, sampled on a
        separate thread so the run is not held up."""
        try:
            self.__dict__.setdefault('_read_times', {}).setdefault(stage, []).append(seconds)
            if (seconds >= SLOW_READ_SECONDS or timed_out) and getattr(self, 'directory', None) is not None:
                from datetime import datetime
                record = {'at': datetime.now().isoformat(timespec='seconds'), 'stage': stage,
                          'seconds': round(seconds, 2), 'timed_out': timed_out}
                self._sampler = threading.Thread(target=self._write_with_load, args=(record,), daemon=True)
                self._sampler.start()
        except Exception:
            pass

    def _write_with_load(self, record):
        try:
            record.update(machine_load())
        except Exception:
            record['load'] = '未能读取'
        try:
            self._write_timing(record)
        except Exception:
            pass

    def _write_timing(self, record):
        import json
        from datetime import datetime
        with _TIMING_LOCK, open(self.directory / 'read-timings.jsonl', 'a', encoding='utf-8') as sink:
            sink.write(json.dumps({'at': datetime.now().isoformat(timespec='seconds'), **record},
                                  ensure_ascii=False) + '\n')

    def write_timing_summary(self):
        """Count, median, 95th percentile and maximum seconds per stage, once per session."""
        times = self.__dict__.pop('_read_times', None)
        if not times:
            return
        try:
            self._write_timing({'summary': {stage: timing_stats(values) for stage, values in times.items()}})
        except Exception:
            pass

    def close(self):
        self.write_timing_summary()
        self.release_left()
        if hasattr(self, "tasker"):
            job = self.tasker.post_stop()
            deadline = time.monotonic() + 10
            while not job.done:
                if time.monotonic() > deadline:
                    raise Attention("识别引擎未确认停止，请核对窗口后恢复队列")
                time.sleep(0.05)
        # Drop the engine and the controller now: only destroying the controller ends Windows' capture of the game
        # window and its yellow border, and a finished session can sit in a reference cycle until Python's cycle
        # collector happens to run (2026-11-21: the border stayed on ZZZ after run 5603c438 ended).
        self.__dict__.pop('tasker', None)
        self.__dict__.pop('controller', None)


_DECOR = "●○◎•·・◆◇■□▶►▸▷>›»<‹«☆★?？|｜\"'“”‘’「」『』…"
_HALF = str.maketrans({"【": "[", "】": "]"})
_FULL = str.maketrans({"(": "（", ")": "）", ":": "：", "!": "！", "?": "？", ",": "，", ";": "；"})


def text_forms(text):
    """Equivalent spellings of one OCR label, raw form first.

    Only whitespace, full/half-width punctuation and decorative glyphs at the
    ends (bullets, arrows, quotes, icon misreads) vary. Characters, digits,
    '.', '+', '-' and '/' are never removed, so values and names are intact.
    """
    import unicodedata
    raw = re.sub(r"\s+", "", text)
    half = unicodedata.normalize("NFKC", raw).translate(_HALF)
    forms = [raw, raw.strip(_DECOR), half.strip(_DECOR), half.strip(_DECOR).translate(_FULL)]
    return [form for i, form in enumerate(forms) if form and form not in forms[:i]]


def match_word(word, pattern):
    """Return the word (normalized text if needed) when any form fully matches."""
    for i, form in enumerate(text_forms(word.text)):
        if re.fullmatch(pattern, form):
            return word if i == 0 else Word(form, word.box, word.score)
    return None


def find(words, pattern, region=None):
    candidates = []
    for word in words:
        if word.score < 0.8:
            continue
        matched = match_word(word, pattern)
        if matched is None:
            continue
        x, y, w, h = word.box
        if region and not (region[0] <= x + w / 2 <= region[2] and region[1] <= y + h / 2 <= region[3]):
            continue
        candidates.append(matched)
    if len(candidates) > 1:
        raise Attention("同一画面出现多个目标，不能确定应该点击哪一个：" + pattern)
    return candidates[0] if candidates else None
