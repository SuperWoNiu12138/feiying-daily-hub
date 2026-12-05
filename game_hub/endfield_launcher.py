"""Official Endfield launcher prerequisite; never starts the game EXE directly."""
from pathlib import Path
import re
import subprocess
import time

import psutil

from .external_process import popen
from .native.session import Attention, Cancelled, Session, game_windows


def launch_spec(catalog, instance_id):
    config, _ = catalog.load()
    instance = next(i for i in config['instances'] if i['id'] == instance_id)
    device = instance.get('savedDevice') or {}
    game = Path(device.get('connectedProgramPath', '')).resolve()
    if game.name.lower() != 'endfield.exe' or not game.is_file():
        raise ValueError('请在 MaaEnd 当前实例连接设置中选择终末地游戏程序')
    configured = catalog.store.setting('endfield_launcher_path', '')
    launcher = Path(configured).resolve() if configured else game.parent.parent.parent / 'Launcher.exe'
    if launcher.name.lower() != 'launcher.exe' or not launcher.is_file():
        raise ValueError('请选择鹰角官方启动器 Launcher.exe；不能选择 Endfield.exe')
    for action in instance.get('preActions', []):
        if action.get('enabled', True) and action.get('program'):
            if Path(action['program']).resolve() == game:
                if action.get('skipIfRunning') is not True or action.get('useCmd'):
                    raise ValueError('MaaEnd 启动游戏的前置操作请勾选“运行中跳过”，并关闭命令行模式；平台不会改写原配置')
    return launcher, game, device.get('windowName') or 'Endfield'


UPDATE_LIMIT = 2 * 3600


def logo_region(width, height):
    """Top-left game logo of the launcher page (fractions of the captured window)."""
    return int(width*.10), int(height*.08), int(width*.25), int(height*.30)


def endfield_logo(logo_words):
    """The logo's small 'ARKNIGHTS / ENDFIELD' lines; the big stylized glyphs read unreliably."""
    texts = {re.sub(r'\s+', '', w.text).upper() for w in logo_words if w.score >= .95}
    return {'ARKNIGHTS', 'ENDFIELD'} <= texts


UPDATE_BUTTONS = '更新游戏|立即更新|更新'
# An update the launcher is already running; the user asked on 2026-10-28 to wait for it rather than stop.
UPDATING = r'正在更新|正在下载|更新中|下载中|正在校验|校验中|正在解压|解压中|正在安装|安装中|暂停|暂停更新|暂停下载'
PROGRESS = r'\d{1,3}(\.\d+)?%'  # only next to the page's button, where the update shows its progress


def page_action(words, width, height, logo_words=()):
    """What the identified Endfield page asks for: ('start'|'update', button), ('updating', None) or None.

    Updating Endfield itself is authorized (user, 2026-10-28); installing, repairing and signing in are not."""
    def matches(pattern, region=False):
        found = [w for w in words if w.score >= .95 and re.fullmatch(pattern, re.sub(r'\s+', '', w.text))]
        return [w for w in found if w.box[0] + w.box[2]/2 > width*.5 and w.box[1] + w.box[3]/2 > height*.65] \
            if region else found
    titles = matches('明日方舟[:：]终末地|终末地|Arknights:Endfield') or endfield_logo(logo_words)
    if not titles:
        return None
    if matches('下载游戏|安装游戏|修复游戏'):
        raise Attention('启动器需要安装或修复游戏，请在官方启动器处理后重试；未点击下载或修复')
    # A launcher without an account shows 登录 in its header, and Endfield still starts from it (user's
    # friend, 2026-10-28). Only a sign-in where the page's button belongs means the game cannot start.
    if matches('登录|立即登录', region=True):
        raise Attention('启动器需要登录才能开始游戏，请在官方启动器登录后重试；未点击登录')
    if matches(UPDATING) or matches(PROGRESS, region=True):
        return 'updating', None
    # The page's own update button, or the one update prompt the launcher shows over it.
    updates = matches(UPDATE_BUTTONS, region=True) or matches('更新游戏|立即更新')
    if len(updates) == 1:
        return 'update', updates[0]
    buttons = matches('开始游戏|启动游戏', region=True)
    if len(buttons) != 1 or updates:
        return None
    return 'start', buttons[0]


class LauncherSession(Session):
    def check_resolution(self, settle_seconds=0):
        # The game-client resolution rule is for 16:9 game windows, not the launcher (v1.0.7 refused it).
        return

    def read(self):
        # The official launcher is not a 16:9 game. Preserve its own screenshot
        # geometry; all target regions are derived from that captured image.
        from maa.pipeline import JOCR
        from .native.session import Word
        self.check()
        self.focus()
        job = self.wait(self.controller.post_screencap())
        if not job.succeeded:
            raise Attention('官方启动器截屏失败')
        self.image = job.get()
        if self.image is None or self.image.size == 0:
            raise Attention('官方启动器截屏为空')
        self.last_words = [Word(r.text, tuple(r.box), r.score)
                           for reco in self.recognize('OCR', JOCR(threshold=.95))
                           for r in reco.all_results if hasattr(r, 'text')]
        return self.last_words

    def logo_words(self):
        """Detect+recognize only inside the logo: its small subtitle is lost in a whole-window read."""
        from maa.pipeline import JOCR
        from .native.session import Word
        height, width = self.image.shape[:2]
        x1, y1, x2, y2 = logo_region(width, height)
        return [Word(r.text, tuple(r.box), r.score)
                for reco in self.recognize('OCR', JOCR(roi=(x1, y1, x2-x1, y2-y1), threshold=.95))
                for r in reco.all_results if hasattr(r, 'text')]


class LauncherPort:
    def __init__(self, launcher, game, title, directory, stopping):
        self.launcher, self.game, self.title = launcher, game, title
        self.directory, self.stopping = directory, stopping
        self.session = None
        self.focus_error = None
        self.started = time.monotonic()
        self.updating = False      # the launcher is updating Endfield; ensure_game keeps waiting
        self.update_clicks = []
        self.next_read = 0

    def trace(self, outcome, **details):
        """One line per click attempt in the run folder, so a slow start shows where the time went."""
        import json
        try:
            Path(self.directory).mkdir(parents=True, exist_ok=True)
            with (Path(self.directory) / 'launcher-trace.jsonl').open('a', encoding='utf-8') as handle:
                handle.write(json.dumps({'t': round(time.monotonic() - self.started, 2), 'outcome': outcome, **details},
                                        ensure_ascii=False) + '\n')
        except OSError:
            pass

    def ready(self):
        import ctypes
        from ctypes import wintypes
        matches, inaccessible = game_windows(self.game, self.title)
        if len(matches) > 1:
            raise Attention('终末地游戏窗口不唯一，未开始 MaaEnd')
        if not matches:
            if inaccessible:
                raise Attention('无法核对游戏窗口权限，未开始 MaaEnd')
            return False
        window, pid = matches[0]
        rect = wintypes.RECT()
        ctypes.windll.user32.GetClientRect(wintypes.HWND(window.hwnd), ctypes.byref(rect))
        return (rect.right >= 800 and rect.bottom >= 450 and
                time.time() - psutil.Process(pid).create_time() >= 5)

    def launch(self):
        # These arguments come from the installed official Endfield shortcut.
        popen([str(self.launcher), '--game=Endfield', '--reason=4'], cwd=self.launcher.parent,
              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def click_start(self):
        if self.updating and time.monotonic() < self.next_read:
            return False  # a long update is checked every few seconds, not refocused twice a second
        if self.session is None:
            # Several processes can share one launcher EXE while it starts; each lookup by
            # path lists the same window, so count distinct windows, not processes.
            paths = set()
            for proc in psutil.process_iter(['name', 'exe']):
                if proc.info['name'].lower() not in ('games.exe', 'launcher.exe') or not proc.info['exe']:
                    continue
                path = Path(proc.info['exe']).resolve()
                if path.is_relative_to(self.launcher.parent):
                    paths.add(path)
            windows = {}
            for path in sorted(paths):
                matches, _ = game_windows(path, '鹰角启动器')
                for window, _ in matches:
                    windows.setdefault(window.hwnd, (path, window))
            candidates = list(windows.values())
            if not candidates:
                self.trace('no-launcher-window')
                return False
            if len(candidates) != 1:
                raise Attention('官方启动器窗口不唯一，未点击')
            from types import SimpleNamespace
            path, window = candidates[0]
            config = SimpleNamespace(game_path=str(path), window_title=window.window_name, timeout_seconds=180)
            self.session = LauncherSession(config, self.directory, self.stopping, attach_only=True)
        try:
            words = self.session.read()
        except Attention as exc:
            if self.update_clicks and '前台' not in str(exc):
                # An update can restart the launcher and replace its window: find it again.
                self.session.close()
                self.session = None
                self.trace('launcher-window-replaced', reason=str(exc))
                return False
            # The launcher may still be animating in; retry within the launch window.
            if '前台' not in str(exc):
                raise
            self.focus_error = str(exc)
            self.trace('focus-failed', reason=str(exc))
            return False
        height, width = self.session.image.shape[:2]
        logo = self.session.logo_words()
        action = self.page_action(words, width, height, logo)
        self.updating = bool(action) and action[0] in ('updating', 'update')
        self.next_read = time.monotonic() + 10
        if action and action[0] == 'updating':
            self.trace('updating', text=[w.text for w in words if w.score >= .95 and re.search(UPDATING, w.text)])
            return False
        if action is None:
            self.trace('page-not-ready', logo=[w.text for w in logo if w.score >= .95],
                       start=[w.text for w in words if '开始' in w.text or '启动' in w.text or '更新' in w.text])
            return False
        # A second read must confirm the same owned page and button.
        words = self.session.read()
        confirmed = self.page_action(words, width, height, self.session.logo_words())
        if confirmed is None or confirmed[0] != action[0] or confirmed[1].text != action[1].text:
            self.trace('confirm-read-changed')
            return False
        if action[0] == 'update':
            # Clicked again only if the launcher still shows it a minute later; never a fourth time.
            if self.update_clicks and time.monotonic() - self.update_clicks[-1] < 60:
                return False
            if len(self.update_clicks) >= 3:
                self.session.evidence('official-launcher-update-stuck')
                raise Attention('已点击官方启动器的更新 3 次仍未开始更新，请在启动器中查看；未开始 MaaEnd')
            self.session.evidence('official-launcher-before-update')
            self.session.click(confirmed[1])
            self.update_clicks.append(time.monotonic())
            self.trace('update-clicked', button=confirmed[1].text)
            return False
        self.session.evidence('official-launcher-before-start')
        self.session.click(confirmed[1])
        self.trace('clicked')
        return True

    def page_action(self, words, width, height, logo):
        try:
            return page_action(words, width, height, logo)
        except Attention:
            # Keep what the launcher showed: without it a stop here cannot be diagnosed later.
            self.session.evidence('official-launcher-attention')
            self.trace('attention', text=[w.text for w in words if w.score >= .95])
            raise

    def click_start_if_open(self):
        """An already open launcher on the Endfield page is clicked directly, without relaunching it."""
        return self.click_start()

    def close(self):
        if self.session:
            self.session.close()


def ensure_game(catalog, snapshot, stopping, log, directory, *, port_factory=LauncherPort,
                clock=time.monotonic, sleep=time.sleep):
    launcher, game, title = launch_spec(catalog, snapshot['instance_id'])
    port = port_factory(launcher, game, title, directory, stopping)
    def check():
        if stopping():
            raise Cancelled()
        if (catalog.current()['id'] != snapshot['instance_id'] or
                catalog.fingerprint(snapshot['instance_id']) != snapshot['fingerprint']):
            raise Attention('启动期间 MaaEnd 实例或设置变化，未开始任务')
        if catalog.store.setting('endfield_launcher_path', '') != snapshot.get('launcher_path', ''):
            raise Attention('启动器路径已变化，未开始任务')
    try:
        check()
        if port.ready():
            sleep(1)
            check()
            if port.ready():
                log('终末地游戏窗口已就绪，复用现有游戏；未直接运行游戏 EXE')
                return
        launched = clock()
        # Relaunching an open launcher reloads its page and delays the button by many seconds.
        reuse = getattr(port, 'click_start_if_open', None)
        clicked = bool(reuse and reuse())
        if clicked:
            log('官方启动器已停在终末地页面，直接点击“开始游戏”，等待终末地窗口；不重复点击')
        else:
            log('通过官方启动器打开终末地；不会直接运行 Endfield.exe')
            port.launch()
        until = launched + 180
        stable = None
        updating = False
        while clock() < until:
            check()
            if port.ready():
                stable = stable if stable is not None else clock()
                if clock() - stable >= 2:
                    log('终末地所属游戏窗口已稳定就绪；登录与日常由 MaaEnd 接续')
                    return
            else:
                stable = None
                if not clicked:
                    clicked = port.click_start()
                    if clicked:
                        log(f'已点击官方启动器“开始游戏”（启动后 {clock() - launched:.0f} 秒），等待终末地窗口；不重复点击')
                if getattr(port, 'updating', False) and not clicked:
                    if not updating:
                        log('官方启动器正在更新终末地，等更新完成后再点击“开始游戏”')
                    updating = True
                    # Each sighting of the update buys another 3 minutes, up to UPDATE_LIMIT in all.
                    until = max(until, min(clock() + 180, launched + UPDATE_LIMIT))
            sleep(.5)
        reason = getattr(port, 'focus_error', None)
        if getattr(port, 'updating', False):
            raise Attention('官方启动器的终末地更新超过 2 小时仍未完成，请在启动器中查看；未开始 MaaEnd')
        raise Attention('未能确认终末地游戏窗口就绪，请查看官方启动器更新或登录提示；未开始 MaaEnd' +
                        (f'（最后一次：{reason}）' if reason else ''))
    finally:
        port.close()
