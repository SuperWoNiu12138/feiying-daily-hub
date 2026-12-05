"""Pixel-geometry checks (no OCR) under simulated lower 16:9 resolutions: settlement card anchors, toggles,
colour states, template HUD. For every historical frame where a check gives a definite answer at the captured
resolution, report whether the degraded frame gives the same answer.

Usage: python scripts/ocr_regression/pixels.py [1600x900 1366x768 1280x720 ...]"""
import collections, hashlib, json, sys
from pathlib import Path
from types import SimpleNamespace

import cv2
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.stdout.reconfigure(encoding='utf-8')
from simulate import degrade
from game_hub.native import batch, battle, reward_screen, zzz, zzz_disc

OUT = ROOT / '.tmp' / 'ocr-regression'
OUT.mkdir(parents=True, exist_ok=True)
SCALES = sys.argv[1:] or ['1600x900', '1366x768', '1280x720']


def preset_borders(img):
    return [b for b in zzz.yellow_boxes(img) if 680 <= b[1] <= 740 and 280 <= b[2] <= 370 and 140 <= b[3] <= 210]


CHECKS = {
    'reward_cards': lambda img: [w.text for w in reward_screen.reward_cards(img)],
    'first_reward_card': lambda img: reward_screen.first_reward_card(img).box,
    'quick_refill_state': batch.quick_refill_state,
    'cost_digit_rect': batch.cost_digit_rect,
    'auto_state': battle.auto_state,
    'zzz_preset_border': preset_borders,
    'zzz_gold_rewards': lambda img: [w.box for w in zzz_disc.DiscPort.gold_rewards(SimpleNamespace(s=SimpleNamespace(image=img)))],
}


def run(fn, img):
    try:
        return fn(img)
    except Exception as exc:  # Attention is the expected "not this screen / not sure" answer
        return 'E:' + str(exc)[:40]


def definite(value):
    return not (value is None or value == [] or (isinstance(value, str) and value.startswith('E:')))


def close(a, b):
    """Same answer; box positions may move by a pixel or two after rescaling."""
    if isinstance(a, (tuple, list)) and isinstance(b, (tuple, list)) and len(a) == len(b):
        return all(close(x, y) for x, y in zip(a, b))
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool):
        return abs(a - b) <= 3
    return a == b


frames, seen = [], set()
for png in sorted((ROOT / 'data/native-runs').glob('*/*.png')):
    data = png.read_bytes()
    digest = hashlib.sha1(data).hexdigest()
    if digest not in seen:
        seen.add(digest)
        frames.append(png)
print('frames', len(frames), flush=True)

stats = {s: collections.defaultdict(collections.Counter) for s in SCALES}
examples = {s: collections.defaultdict(list) for s in SCALES}
for i, png in enumerate(frames):
    img = cv2.imread(str(png))
    if img is None or img.shape[:2] != (1080, 1920):
        continue
    base = {name: run(fn, img) for name, fn in CHECKS.items()}
    for s in SCALES:
        low = degrade(img, s)
        for name, fn in CHECKS.items():
            if not definite(base[name]):
                if definite(got := run(fn, low)):
                    stats[s][name]['false_positive'] += 1
                    examples[s][name].append((str(png.relative_to(ROOT / 'data/native-runs')), base[name], got))
                continue
            got = run(fn, low)
            key = 'same' if close(base[name], got) else ('lost' if not definite(got) else 'different')
            stats[s][name][key] += 1
            if key != 'same':
                examples[s][name].append((str(png.relative_to(ROOT / 'data/native-runs')), base[name], got))
    if i % 500 == 0:
        print(i, flush=True)

report = {s: {n: dict(c) for n, c in stats[s].items()} for s in SCALES}
(OUT / 'pixels.json').write_text(json.dumps({'stats': report, 'examples': {s: {n: v[:8] for n, v in examples[s].items()} for s in SCALES}},
                                            ensure_ascii=False, indent=1, default=str), encoding='utf-8')
for s in SCALES:
    print('\n==', s)
    for name in CHECKS:
        c = stats[s][name]
        print(f'  {name:20} same {c["same"]:4}  lost {c["lost"]:4}  different {c["different"]:3}  new-positive {c["false_positive"]:3}')
        for f, a, b in examples[s][name][:3]:
            print('      ', f, '|', str(a)[:60], '->', str(b)[:60])
