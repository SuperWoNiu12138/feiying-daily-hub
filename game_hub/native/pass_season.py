"""When the current battle pass season ends (user, 2026-11-09: once it has ended, skip the pass item instead of
pausing; the game removes the menu entry until the next version).

The end comes from the pass page's own countdown and is kept in the data dir, shared by the game's accounts. It only
explains a missing entry: a present entry is always used, and a missing one before the end, without a reading, or
long after it still pauses as an unknown screen."""
import json
import re
from datetime import datetime, timedelta, timezone

from .session import Unavailable

FILES = {'starrail': 'starrail-pass-season.json', 'zzz': 'zzz-pass-season.json'}
PREFIX = {'starrail': '剩余时间', 'zzz': '本期剩余'}
LABEL = {'starrail': '无名勋礼', 'zzz': '丽都城募'}
WINDOW = timedelta(days=14)
# Seasons already seen ending, for installs that never read that season's countdown (user, 2026-11-09: friends
# should not wait a whole season). StarRail: the 2026-11-08 10:07 JST page showed 剩余时间 18小时52分钟23秒.
# A saved reading always wins; WINDOW keeps an old entry from explaining anything later.
KNOWN_ENDS = {'starrail': datetime(2026, 11, 8, 19, 59, 59, tzinfo=timezone.utc)}
UNIT ={'days': timedelta(days=1), 'hours': timedelta(hours=1), 'minutes': timedelta(minutes=1),
        'seconds': timedelta(seconds=1)}


def now():
    return datetime.now(timezone.utc)


def remaining(game, text):
    """The countdown text -> (remaining, its last shown unit), e.g. '本期剩余20天' -> (20 days, 1 day); else None.
    ZZZ's last day reads '①本期剩余05时50分' (clock icon read as ①, 2026-10-18)."""
    match = re.fullmatch(r'[①?？]?' + re.escape(PREFIX[game]) + r'(?:(?P<days>\d+)天)?(?:(?P<hours>\d+)小?时)?'
                         r'(?:(?P<minutes>\d+)分钟?)?(?:(?P<seconds>\d+)秒)?', re.sub(r'\s+', '', text))
    if not match or not any(match.groups()):
        return None
    shown = {k: int(v) for k, v in match.groupdict().items() if v is not None}
    return sum((UNIT[k] * v for k, v in shown.items()), timedelta()), UNIT[list(shown)[-1]]


def _path(session, game):
    directory = getattr(session, 'directory', None)  # <data>/native-runs/<run>
    return directory.parent.parent / FILES[game] if directory is not None else None


def record(session, game, words, region, at=None):
    """Keep the season end from one sure countdown reading inside region; anything unclear records nothing.
    A whole-day countdown may hide up to a day: the latest possible end is kept, so the skip never starts early."""
    path = _path(session, game)
    x1, y1, x2, y2 = region
    reads = [w for w in words if w.score >= .95 and remaining(game, w.text) is not None and
             x1 <= w.box[0] <= x2 and y1 <= w.box[1] <= y2]
    if path is None or len(reads) != 1:
        return
    at = at or now()
    left, unit = remaining(game, reads[0].text)
    path.write_text(json.dumps({'ends_at': (at + left + (unit if unit > timedelta(seconds=1) else timedelta())).isoformat(),
                                'read_at': at.isoformat()}), encoding='utf-8')


def ended(session, game, at=None):
    """The latest known season end (saved reading or KNOWN_ENDS) when it has passed within WINDOW, else None."""
    known = [KNOWN_ENDS[game]] if game in KNOWN_ENDS else []
    path = _path(session, game)
    if path is not None and path.exists():
        try:
            known.append(datetime.fromisoformat(json.loads(path.read_text(encoding='utf-8'))['ends_at']))
        except (ValueError, KeyError, TypeError):
            pass
    if not known:
        return None
    ends = max(known)
    at = at or now()
    return ends if ends <= at < ends + WINDOW else None


def skip(game, ends):
    raise Unavailable(f'本期{LABEL[game]}已于 {ends.astimezone().strftime("%m-%d %H:%M")} 结束，菜单里没有入口；未执行')
