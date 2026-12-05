"""How the window looks: the 绯英 theme (user request 2026-10-29, on by default) and which games the user has the
helper manage.

The theme replaces v1.0.24's minimal mode. On: 绯英's pink palette, pictures, voice and name. Off ('plain'): a neutral
palette, no pictures, plain official wording, the name 游戏日常小助手 and a neutral window/tray icon. Somebody who had
minimal mode on (no pictures) gets the plain theme. The EXE's own icon is fixed at build time and stays 绯英's.

A game left out disappears from the window and from login auto-run; its saved profile, rules and history stay,
so ticking it again brings everything back. MCP and REST still accept explicit requests for it.

The plain theme's header picture can be the user's own (user request 2026-10-30): saved as a 256 px square PNG in
the data directory, so upgrades keep it; removing it brings back the neutral picture. The window/tray icon stays.

close_after_daily lists the games to close once their dailies are done (after_daily.py).

run_order is the 全部执行 order the user dragged (user request 2026-11-02): 全部执行, the login start and the daily
schedule all queue in it. Which games those run stays where it was; a config without an order keeps GAMES order."""
import io
import os

GAMES = ('endfield', 'starrail', 'zzz')
THEMES = ('feiying', 'plain')
NAMES = {'feiying': '绯英小助手', 'plain': '游戏日常小助手'}
# Short form used inside sentences ("打开绯英点取消" / "打开小助手点取消").
SHORT = {'feiying': '绯英', 'plain': '小助手'}


def _complete_order(listed):
    """Every game once, in the listed order; games the list leaves out go last."""
    known = [g for g in dict.fromkeys(listed) if g in GAMES]
    return known + [g for g in GAMES if g not in known]


def load(store):
    saved = store.setting('preferences') or {}
    games = [g for g in GAMES if g in saved.get('games', GAMES)]
    theme = saved.get('theme')
    if theme not in THEMES:
        theme = 'plain' if saved.get('minimal') else 'feiying'  # saved before v1.0.40
    closing = [g for g in GAMES if g in saved.get('close_after_daily', ())]
    return {'theme': theme, 'games': games or list(GAMES), 'close_after_daily': closing,
            'run_order': _complete_order(saved.get('run_order', ())), 'avatar': avatar_version(store)}


def save(store, theme=None, games=None, close_after_daily=None, run_order=None):
    current = load(store)
    if run_order is not None:
        if any(g not in GAMES for g in run_order) or len(set(run_order)) != len(run_order):
            raise ValueError('不支持的顺序')
        current['run_order'] = _complete_order(run_order)
    if close_after_daily is not None:
        if any(g not in GAMES for g in close_after_daily):
            raise ValueError('不支持的游戏')
        current['close_after_daily'] = [g for g in GAMES if g in close_after_daily]
    if games is not None:
        if not games or any(g not in GAMES for g in games):
            raise ValueError('至少选择一个游戏')
        current['games'] = [g for g in GAMES if g in games]
    if theme is not None:
        if theme not in THEMES:
            raise ValueError('不支持的主题')
        current['theme'] = theme
    store.set_setting('preferences', {'theme': current['theme'], 'games': current['games'],
                                      'close_after_daily': current['close_after_daily'],
                                      'run_order': current['run_order']})
    return current


AVATAR_FILE = 'plain-avatar.png'
AVATAR_SIZE = 256
AVATAR_MAX_BYTES = 5 * 1024 * 1024


def avatar_path(store):
    return store.directory / AVATAR_FILE


def avatar_version(store):
    """Changes whenever the picture does, so the window reloads it; None while the neutral picture is shown."""
    path = avatar_path(store)
    return str(path.stat().st_mtime_ns) if path.is_file() else None


def save_avatar(store, data):
    """Centre square of the picture, scaled to AVATAR_SIZE and saved as PNG; anything not a picture is refused."""
    from PIL import Image, ImageOps, UnidentifiedImageError
    if not data:
        raise ValueError('没有收到图片')
    if len(data) > AVATAR_MAX_BYTES:
        raise ValueError('图片不能超过 5 MB')
    try:
        with Image.open(io.BytesIO(data)) as image:
            if image.format not in ('PNG', 'JPEG', 'WEBP', 'GIF', 'BMP'):
                raise ValueError('只支持 PNG、JPG、WEBP、GIF 或 BMP 图片')
            if image.width * image.height > 40_000_000:
                raise ValueError('图片尺寸太大，请换一张小一些的')
            image.seek(0)
            picture = ImageOps.exif_transpose(image).convert('RGBA')
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise ValueError('无法识别这张图片，请换一张 PNG、JPG 或 WEBP') from None
    picture = ImageOps.fit(picture, (AVATAR_SIZE, AVATAR_SIZE), Image.Resampling.LANCZOS)
    path = avatar_path(store)
    temporary = path.with_suffix('.tmp')
    picture.save(temporary, 'PNG')
    os.replace(temporary, path)
    return load(store)


def remove_avatar(store):
    avatar_path(store).unlink(missing_ok=True)
    return load(store)


def brand(store, short=True):
    """The helper's name for the saved theme: 绯英 / 小助手 inside sentences, the full name otherwise."""
    theme = load(store)['theme']
    return (SHORT if short else NAMES)[theme]
