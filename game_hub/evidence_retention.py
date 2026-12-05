"""Keeps data/native-runs bounded (user request 2026-11-01): a switch of the user's own, off by default.

Once a day while idle, removes only *.png of finished runs: exact duplicates first, then, above CAP_BYTES, the oldest
frames of whichever kind of screen takes the most space, so repetitive pages thin out before rare ones. Never removed:
*.json/*.jsonl/*.log, runs named in starrail-validation.json, what the next diagnostics export would pick, the newest
frames of the classes the recognition replays read (CLASS_KEEP), frames of unfinished runs and unknown folders."""
import hashlib
import logging
import re
import time
from collections import defaultdict
from pathlib import Path

from .diagnostics import RECENT_RUNS, exported_pictures

SETTING = 'evidence_retention'
LAST_KEY = 'evidence_retention_last'
CAP_BYTES = 4 * 1024 ** 3
RECENT_SECONDS = 3 * 86400  # kept out of duplicate removal, and thinned only if older frames cannot meet the cap
PASS_INTERVAL = 86400
TICK_SECONDS = 600
ACTIVE = ('queued', 'running', 'cancelling')
# 2026-11-01: at most about 2 GB together, well under the cap, so the cap holds even if only these remain.
CLASS_KEEP = {'relic': 1000, 'disc': 600, 'attention': 300, 'settlement': 300}


def _plain_name(name):
    return re.sub(r'^acct\d+-', '', name)  # multi-account runs prefix every frame


def frame_class(name):
    """The frames scripts/ocr_regression/equipment.py and settlement.py read."""
    name = _plain_name(name)
    if name.startswith('relic-'):
        return 'relic'
    if re.match(r'zzz-disc-(item|mark)', name):
        return 'disc'
    if name.startswith('attention'):
        return 'attention'
    return 'settlement' if 'settlement' in name else None


def frame_kind(path):
    return re.sub(r'\d+', '#', _plain_name(path.stem))


def _digest(path):
    return hashlib.sha1(path.read_bytes()).hexdigest()


def plan(directory, runs, validation, now, cap=CAP_BYTES, class_keep=CLASS_KEEP):
    """What a pass would remove. Reads only; `runs` are rows with id, status and created_at."""
    root = Path(directory) / 'native-runs'
    finished = {run['id'] for run in runs if run['status'] not in ACTIVE}
    newest = sorted(runs, key=lambda run: run['created_at'], reverse=True)[:RECENT_RUNS]
    frames, protected = {}, set()
    folders = [folder for folder in root.iterdir() if folder.is_dir()] if root.is_dir() else []
    for folder in folders:
        for path in folder.glob('*.png'):
            stat = path.stat()
            frames[path] = (stat.st_mtime, stat.st_size)
        if folder.name not in finished or folder.name in validation:
            protected.update(folder.glob('*.png'))
    for run in newest:
        if (root / run['id']).is_dir():
            protected |= exported_pictures(root / run['id'])
    recent = {path for path, (mtime, _) in frames.items() if now - mtime < RECENT_SECONDS}
    by_size = defaultdict(list)
    for path, (_, size) in frames.items():
        by_size[size].append(path)
    twins = defaultdict(list)
    for same_size in by_size.values():
        if len(same_size) > 1:  # a frame of unique size has no twin: no need to read it
            for path in same_size:
                twins[_digest(path)].append(path)
    duplicates = []
    for group in twins.values():
        group.sort(key=lambda path: (frames[path][0], str(path)))
        stays = {path for path in group if path in protected or path in recent}
        for path in group:  # the replays pick frames by name: each class keeps its own copy
            label = frame_class(path.name)
            if label and all(frame_class(kept.name) != label for kept in stays):
                stays.add(path)
        stays = stays or set(group[:1])
        duplicates += [path for path in group if path not in stays]
    remaining = {path: value for path, value in frames.items() if path not in set(duplicates)}
    by_class = defaultdict(list)
    for path in remaining:
        if label := frame_class(path.name):
            by_class[label].append(path)
    for label, paths in by_class.items():
        paths.sort(key=lambda path: remaining[path][0], reverse=True)
        protected.update(paths[:class_keep.get(label, 0)])
    total = sum(size for _, size in remaining.values())
    evicted = []
    for pool in ([path for path in remaining if path not in protected and path not in recent],
                 [path for path in remaining if path not in protected and path in recent]):
        kinds, sizes = defaultdict(list), defaultdict(int)
        for path in sorted(pool, key=lambda path: (remaining[path][0], str(path))):
            kinds[frame_kind(path)].append(path)
            sizes[frame_kind(path)] += remaining[path][1]
        while total > cap and kinds:
            kind = max(kinds, key=lambda name: (sizes[name], name))
            path = kinds[kind].pop(0)
            size = remaining[path][1]
            evicted.append(path)
            total -= size
            sizes[kind] -= size
            if not kinds[kind]:
                del kinds[kind]
    return {'duplicates': duplicates, 'evicted': evicted, 'png_bytes': sum(size for _, size in frames.values()),
            'duplicate_bytes': sum(frames[path][1] for path in duplicates),
            'evicted_bytes': sum(frames[path][1] for path in evicted),
            'after_bytes': total, 'over_cap': total > cap}


def run_rows(store):
    with store.connect() as db:
        return [dict(row) for row in db.execute('SELECT id, status, created_at FROM runs').fetchall()]


def validation_ids():
    from .native.session import ASSETS
    path = ASSETS / 'starrail-validation.json'
    return set(re.findall(r'[0-9a-f]{32}', path.read_text(encoding='utf-8'))) if path.is_file() else set()


def busy(store):
    from .autostart import pending
    return pending(store) is not None or any(row['status'] in ACTIVE for row in run_rows(store))


def enabled(store):
    return bool((store.setting(SETTING) or {}).get('enabled'))


def set_enabled(store, value):
    store.set_setting(SETTING, {'enabled': bool(value)})


def status(store, directory):
    root = Path(directory) / 'native-runs'
    return {'enabled': enabled(store), 'cap_bytes': CAP_BYTES, 'last': store.setting(LAST_KEY),
            'png_bytes': sum(path.stat().st_size for path in root.glob('*/*.png'))}


def tick(store, directory, now=None):
    """One pass when on, idle and due; returns its summary or None."""
    now = time.time() if now is None else now
    last = store.setting(LAST_KEY)
    if not enabled(store) or (last and now - last['at'] < PASS_INTERVAL) or busy(store):
        return None
    result = plan(directory, run_rows(store), validation_ids(), now)
    removed = freed = 0
    for index, path in enumerate(result['duplicates'] + result['evicted']):
        if index % 50 == 0 and busy(store):
            logging.info('Evidence retention stopped for a run after removing %d frames', removed)
            return None
        size = path.stat().st_size if path.exists() else 0
        path.unlink(missing_ok=True)
        removed += 1
        freed += size
    if not removed and busy(store):
        return None
    summary = {'at': now, 'removed': removed, 'freed_bytes': freed, 'after_bytes': result['after_bytes'],
               'over_cap': result['over_cap']}
    store.set_setting(LAST_KEY, summary)
    logging.info('Evidence retention: %s', summary)
    if result['over_cap']:
        logging.warning('Evidence retention: protected frames alone exceed the cap')
    return summary
