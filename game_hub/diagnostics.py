"""One-click bug report: a zip with version/system info, recent runs, their evidence and desktop.log.

Personal data is removed before anything is written: account/UID text is blacked out in screenshots
(found from each screenshot's OCR json, plus the games' fixed UID corners as a fallback), replaced in
json and logs, the Windows user name is stripped from paths, and the database itself is never included."""
import json
import os
import platform
import re
import zipfile
from datetime import datetime
from pathlib import Path

from .version import VERSION

RECENT_RUNS = 3
SCREENSHOTS_PER_RUN = 15
LOG_TAIL_BYTES = 2 * 1024 * 1024
# Where the games always print the UID on a 1920x1080 frame (x1, y1, x2, y2).
UID_CORNERS = {'starrail': (0, 1028, 330, 1080), 'zzz': (1690, 1040, 1920, 1080)}
ACCOUNT = re.compile(r'UID|\d+\*{2,}\d+', re.I)


def scrub_text(text):
    """Same rules as redact() plus UID/account/user name, without its 2000-character cut."""
    text = re.sub(r'(?i)(UID[:：]?\s*)\d+', r'\1[已隐藏]', text)
    text = re.sub(r'\d+\*{2,}\d+', '[账号已隐藏]', text)
    user = os.environ.get('USERNAME')
    if user:
        text = re.sub(re.escape(user), '%USERNAME%', text, flags=re.I)
    text = re.sub(r"(?i)(bearer\s+)[\w.\-]+", r"\1[已隐藏]", text)
    text = re.sub(r'(?i)((?:token|password|secret|authorization|api[_-]?key)["\s]*[:=]["\s]*)[^\s,;}]+',
                  r'\1[已隐藏]', text)
    text = re.sub(r"(?<!\d)1[3-9]\d{9}(?!\d)", "[手机号已隐藏]", text)
    return re.sub(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", "[邮箱已隐藏]", text)


def sensitive_words(words, game):
    """Account words: text with UID / masked phone, words inside the game's UID corner, and words
    right after a separate 'UID:' word on the same row (OCR often splits the label from the number)."""
    words = [w for w in words if isinstance(w, dict) and isinstance(w.get('box'), list) and len(w['box']) == 4]
    corner = UID_CORNERS.get(game)
    labels = [w for w in words if re.search(r'UID', str(w.get('text', '')), re.I)]
    found = []
    for w in words:
        x, y, width, height = w['box']
        cx, cy = x + width / 2, y + height / 2
        if ACCOUNT.search(str(w.get('text', ''))):
            found.append(w)
        elif corner and corner[0] <= cx <= corner[2] and corner[1] <= cy <= corner[3]:
            found.append(w)
        elif any(0 <= x - (l['box'][0] + l['box'][2]) <= 40 and abs(cy - (l['box'][1] + l['box'][3] / 2)) <= 12
                 for l in labels):
            found.append(w)
    return found


def scrub_words(text, game):
    """Evidence json: blank sensitive word texts structurally, then apply the text rules."""
    try:
        words = json.loads(text)
    except ValueError:
        return scrub_text(text)
    if isinstance(words, list):
        hidden = {id(w) for w in sensitive_words(words, game)}
        for w in words:
            if id(w) in hidden:
                w['text'] = '[已隐藏]'
        text = json.dumps(words, ensure_ascii=False, indent=2)
    return scrub_text(text)


def masked_image(path, words, game, *, full):
    """Black out account text; full-resolution PNG for key frames, smaller JPEG for the rest."""
    import cv2
    from .native.session import read_image
    image = read_image(path)
    if image is None:
        return None, None
    height, width = image.shape[:2]
    rects = [(x - 4, y - 4, x + w + 4, y + h + 4) for x, y, w, h in (word['box'] for word in sensitive_words(words, game))]
    if (width, height) == (1920, 1080) and game in UID_CORNERS:
        rects.append(UID_CORNERS[game])
    for x1, y1, x2, y2 in rects:
        image[max(0, y1):min(height, y2), max(0, x1):min(width, x2)] = 0
    if full:
        ok, data = cv2.imencode('.png', image)
        return (data.tobytes() if ok else None), '.png'
    scale = min(1.0, 1280 / max(width, 1))
    small = cv2.resize(image, (int(width * scale), int(height * scale)), interpolation=cv2.INTER_AREA)
    ok, data = cv2.imencode('.jpg', small, [cv2.IMWRITE_JPEG_QUALITY, 85])
    return (data.tobytes() if ok else None), '.jpg'


def is_attention(path):
    """The frame a run stopped on, including a multi-account run's acct<N>- prefix."""
    return re.match(r'(acct\d+-)?attention', path.name) is not None


def exported_pictures(evidence):
    """The screenshots of one run that a diagnostics package carries."""
    pictures = sorted(evidence.glob('*.png'), key=lambda p: p.stat().st_mtime)
    return {p for p in pictures if is_attention(p)} | set(pictures[-SCREENSHOTS_PER_RUN:])


def game_window_sizes(game_path):
    """Client sizes of the saved game's open windows (read-only); the usual cause of "cannot recognize"."""
    if not game_path:
        return None
    try:
        import ctypes
        from ctypes import wintypes
        from .native.session import game_windows
        matches, _ = game_windows(game_path)
        sizes = []
        for window, _pid in matches:
            rect = wintypes.RECT()
            ctypes.windll.user32.GetClientRect(wintypes.HWND(window.hwnd), ctypes.byref(rect))
            sizes.append({'title': window.window_name, 'client': f'{rect.right}x{rect.bottom}'})
        return sizes
    except Exception as exc:  # diagnostics must never fail on a probe
        return f'unavailable: {type(exc).__name__}'


def system_info(store, directory):
    info = {'version': VERSION, 'exported_at': datetime.now().isoformat(timespec='seconds'),
            'windows': platform.platform(), 'python': platform.python_version()}
    from .native.session import ASSETS
    # Only whether the folders are plain ASCII, never the paths themselves (they contain user names).
    info['install_path_ascii'] = str(ASSETS).isascii()
    info['data_path_ascii'] = str(Path(directory).resolve()).isascii()
    try:
        import ctypes
        screen = ctypes.windll.user32.GetDC(0)
        # Physical pixels (DESKTOPHORZRES/VERTRES) without changing this process's DPI awareness.
        info['screen'] = f'{ctypes.windll.gdi32.GetDeviceCaps(screen, 118)}x{ctypes.windll.gdi32.GetDeviceCaps(screen, 117)}'
        ctypes.windll.user32.ReleaseDC(0, screen)
        info['elevated'] = bool(ctypes.windll.shell32.IsUserAnAdmin())
    except (AttributeError, OSError):
        pass
    games = {}
    for game in ('starrail', 'zzz'):
        saved = store.setting('native_' + game) or {}
        config = saved.get('config', saved) if isinstance(saved, dict) else {}
        games[game] = {'configured': bool(config), 'tasks': config.get('tasks'), 'stage': config.get('stage'),
                       'window_title': config.get('window_title'),
                       'game_exe': Path(config['game_path']).name if config.get('game_path') else None,
                       'game_windows': game_window_sizes(config.get('game_path'))}
    games['endfield'] = {'maaend_selected': bool(store.setting('maaend_path')),
                         'launcher_selected': bool(store.setting('endfield_launcher_path'))}
    info['games'] = games
    return info


def export(store, directory, destination=None):
    directory = Path(directory)
    destination = Path(destination) if destination else desktop_folder()
    destination.mkdir(parents=True, exist_ok=True)
    from .preferences import brand
    target = destination / f'{brand(store)}诊断包-v{VERSION}-{datetime.now():%Y%m%d-%H%M%S}.zip'
    runs = store.runs(RECENT_RUNS)
    with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as zf:
        zf.writestr('info.json', json.dumps(system_info(store, directory), ensure_ascii=False, indent=2))
        zf.writestr('说明.txt', ('这是' + brand(store, short=False) + '的诊断包，用于反馈问题。截图中的 UID、账号已涂黑，日志中的账号与用户名已替换，不含配置数据库。\r\n').encode('utf-8-sig'))
        for game in ('starrail', 'zzz'):  # latest 检测运行环境 verdict and its screenshot
            inspect = directory / 'native-inspect' / game
            result = inspect / 'env-check-result.json'
            if result.is_file():
                zf.writestr(f'env-check/{game}.json', scrub_text(result.read_text(encoding='utf-8', errors='replace')))
                picture = inspect / 'env-check.png'
                if picture.is_file():
                    try:
                        words = json.loads((inspect / 'env-check.json').read_text(encoding='utf-8'))
                    except (OSError, ValueError):
                        words = []
                    data, suffix = masked_image(picture, words if isinstance(words, list) else [], game, full=False)
                    if data:
                        zf.writestr(f'env-check/{game}-screen{suffix}', data)
        log = directory / 'desktop.log'
        if log.is_file():
            with log.open('rb') as handle:
                handle.seek(max(0, log.stat().st_size - LOG_TAIL_BYTES))
                zf.writestr('desktop.log', '\n'.join(scrub_text(line) for line in
                                                     handle.read().decode('utf-8', 'replace').splitlines()))
        for run in runs:
            folder = f"runs/{run['created_at'][:19].replace(':', '')}-{run['game']}-{run['id'][:8]}/"
            record = {key: run.get(key) for key in ('id', 'game', 'profile_name', 'status', 'created_at',
                                                   'started_at', 'finished_at', 'message', 'items')}
            zf.writestr(folder + 'run.json', scrub_text(json.dumps(record, ensure_ascii=False, indent=2)))
            events = store.events(run['id'], 0, 2000)
            zf.writestr(folder + 'log.txt', '\n'.join(f"{e['timestamp']} [{e['level']}] {scrub_text(e['message'])}"
                                                    for e in events))
            evidence = directory / 'native-runs' / run['id']
            if not evidence.is_dir():
                continue
            keep = exported_pictures(evidence)
            for path in sorted(evidence.iterdir()):
                if path.suffix == '.json':
                    zf.writestr(folder + path.name, scrub_words(path.read_text(encoding='utf-8', errors='replace'), run['game']))
                elif path.suffix == '.jsonl':
                    zf.writestr(folder + path.name, scrub_text(path.read_text(encoding='utf-8', errors='replace')))
            maa_log = evidence / 'debug' / 'maafw.log'
            if maa_log.is_file():  # MaaFramework's connect-phase log: which capture step failed
                with maa_log.open('rb') as handle:
                    handle.seek(max(0, maa_log.stat().st_size - LOG_TAIL_BYTES))
                    zf.writestr(folder + 'maafw.log', '\n'.join(scrub_text(line) for line in
                                                            handle.read().decode('utf-8', 'replace').splitlines()))
            for path in sorted(keep):
                words = []
                sidecar = path.with_suffix('.json')
                if sidecar.is_file():
                    try:
                        words = json.loads(sidecar.read_text(encoding='utf-8'))
                    except ValueError:
                        words = []
                data, suffix = masked_image(path, words if isinstance(words, list) else [], run['game'],
                                            full=is_attention(path))
                if data:
                    zf.writestr(folder + path.stem + suffix, data)
    return target


def desktop_folder():
    """The user's real Desktop (it can be redirected, e.g. to OneDrive); data/diagnostics otherwise."""
    try:
        import ctypes
        from ctypes import wintypes
        buffer = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 0x0010, None, 0, buffer) == 0 and buffer.value:
            return Path(buffer.value)
    except (AttributeError, OSError):
        pass
    return Path.home() / 'Desktop'


def reveal(path):
    import subprocess
    subprocess.Popen(['explorer.exe', '/select,', str(path)])


__all__ = ['export', 'reveal', 'scrub_text']
