"""StarRail batch count plus/minus (batch.count_control) on historical frames, no OCR, no game.

For every 1920x1080 frame under data/native-runs (and any extra evidence directories, searched recursively):
- detections, each checked against the frame's sibling .json words: a detection on a frame without '挑战次数' is a
  false positive;
- challenge-page frames (words contain '挑战次数') where neither button was found, with the panel brightness, so
  each can be checked to be dim (sliding in) or otherwise not clickable;
- frames where the templates used up to v1.0.88 match, and whether the detector agrees on the position.
Scales (e.g. 1366x768) shrink and enlarge each frame like simulate.degrade and compare with the native answer.

Usage: python -I scripts/ocr_regression/count_controls.py [1600x900 1366x768 ...] [extra evidence dir ...]"""
import collections, hashlib, json, re, sys
from pathlib import Path

import cv2
import numpy as np
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.stdout.reconfigure(encoding='utf-8')
from simulate import degrade
from game_hub.native.batch import COUNT_CONTROL_RECTS, count_control
from game_hub.native.session import Attention
from game_hub.native.ui import screens

OUT = ROOT / '.tmp' / 'ocr-regression'
OUT.mkdir(parents=True, exist_ok=True)
SCALES = ['native'] + [a for a in sys.argv[1:] if re.fullmatch(r'\d+x\d+', a)]
EXTRA = [Path(a) for a in sys.argv[1:] if not re.fullmatch(r'\d+x\d+', a)]
IMAGES = ROOT / 'assets' / 'native' / 'image'

# Exactly the template lookups select_count fell back on up to v1.0.88: (label, template, rect, threshold, side).
TEMPLATES = [('v46', 'sr_batch_plus_v46', (1790, 850, 1900, 930), .95, '+'),
             ('v46_idle', 'sr_batch_plus_v46_idle', (1790, 850, 1900, 930), .95, '+')]
for name in ('次数加-其他', '次数减-其他', '次数加-饰品提取', '次数减-饰品提取'):
    area = screens()['sr/challenge_mission/' + name]
    TEMPLATES.append((name, area['template'], tuple(area['rect']), area.get('threshold', .88), '+' if '加' in name else '-'))
TPL = {t[1]: cv2.imread(str(IMAGES / f'{t[1]}.png')) for t in TEMPLATES}


def load(path):
    return cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_COLOR)


def words(png):
    try:
        data = json.loads(png.with_suffix('.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    return [w.get('text', '') for w in data if isinstance(w, dict)] if isinstance(data, list) else None


def detect(img, direction):
    try:
        return count_control(img, direction)
    except Attention:
        return 'ambiguous'


def template_hits(img):
    hits = {}
    for label, name, (x1, y1, x2, y2), threshold, side in TEMPLATES:
        crop = img[y1:y2, x1:x2]
        _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(crop, TPL[name], cv2.TM_CCOEFF_NORMED))
        if score >= threshold:
            h, w = TPL[name].shape[:2]
            hits[label] = (side, (x1 + x, y1 + y, w, h), round(float(score), 3))
    return hits


def centre(box):
    return box[0] + box[2] / 2, box[1] + box[3] / 2


def agree(a, b, tolerance=3):
    (ax, ay), (bx, by) = centre(a), centre(b)
    return abs(ax - bx) <= tolerance and abs(ay - by) <= tolerance


def brightness(img):
    """Brightest pill-like pixel per search rect: < 200 means no white fill (dim or disabled)."""
    return [int(img[y1:y2, x1:x2].min(axis=2).max()) for x1, y1, x2, y2 in COUNT_CONTROL_RECTS]


frames, seen = [], set()
for png in sorted((ROOT / 'data/native-runs').glob('*/*.png')) + sorted(p for d in EXTRA for p in d.rglob('*.png')):
    digest = hashlib.sha1(png.read_bytes()).hexdigest()
    if digest not in seen:
        seen.add(digest)
        frames.append(png)
print('frames', len(frames), 'scales', SCALES, flush=True)


def label(png):
    for base in [ROOT / 'data/native-runs'] + EXTRA:
        try:
            return str(png.relative_to(base))
        except ValueError:
            pass
    return str(png)


report = {s: collections.defaultdict(list) for s in SCALES}
counts = {s: collections.Counter() for s in SCALES}
for i, png in enumerate(frames):
    img = load(png)
    if img is None or img.shape[:2] != (1080, 1920):
        continue
    texts = words(png)
    challenge = texts is not None and any('挑战次数' in t for t in texts)
    native = None
    for s in SCALES:
        low = img if s == 'native' else degrade(img, s)
        got = {d: detect(low, d) for d in '+-'}
        c, r = counts[s], report[s]
        c['frames'] += 1
        c['challenge_frames'] += challenge
        for d, box in got.items():
            if box is None:
                continue
            c[f'found{d}'] += 1
            if box == 'ambiguous':
                c['ambiguous'] += 1
                r['ambiguous'].append((label(png), d))
            elif not challenge:
                c['false_positive'] += 1
                r['false_positive'].append((label(png), d, box, 'no words' if texts is None else 'no 挑战次数'))
        if challenge and got['+'] is None and got['-'] is None:
            c['challenge_none'] += 1
            r['challenge_none'].append((label(png), brightness(low)))
        for name, (side, box, score) in template_hits(low).items():
            mine = got[side]
            key = 'agree' if mine not in (None, 'ambiguous') and agree(mine, box) else \
                  'detector_none' if mine is None else 'disagree'
            c[f'template_{key}'] += 1
            if key != 'agree':
                r[f'template_{key}'].append((label(png), name, box, score, mine, brightness(low)))
        if s == 'native':
            native = got
        else:
            for d in '+-':
                a, b = native[d], got[d]
                if a is None and b is None:
                    continue
                key = ('same' if a not in (None, 'ambiguous') and b not in (None, 'ambiguous') and agree(a, b)
                       else 'lost' if b is None else 'gained' if a is None else 'different')
                c[f'vs_native_{key}'] += 1
                if key != 'same':
                    r[f'vs_native_{key}'].append((label(png), d, a, b))
    if i % 500 == 0:
        print(i, flush=True)

(OUT / 'count_controls.json').write_text(json.dumps({'counts': counts, 'frames': report}, ensure_ascii=False, indent=1,
                                                    default=str), encoding='utf-8')
for s in SCALES:
    c, r = counts[s], report[s]
    print(f'\n== {s}: frames {c["frames"]}, challenge-page frames {c["challenge_frames"]}')
    print(f'  found plus {c["found+"]}  minus {c["found-"]}  ambiguous {c["ambiguous"]}  false positives {c["false_positive"]}')
    print(f'  challenge frames with neither found {c["challenge_none"]}')
    print(f'  template matches: detector agrees {c["template_agree"]}, finds nothing {c["template_detector_none"]}, '
          f'elsewhere {c["template_disagree"]}')
    if s != 'native':
        print(f'  vs native: same {c["vs_native_same"]}  lost {c["vs_native_lost"]}  gained {c["vs_native_gained"]}  '
              f'different {c["vs_native_different"]}')
    for key in ('false_positive', 'ambiguous', 'template_disagree', 'vs_native_gained', 'vs_native_different', 'vs_native_lost'):
        for row in r[key][:12]:
            print('   ', key, row)
