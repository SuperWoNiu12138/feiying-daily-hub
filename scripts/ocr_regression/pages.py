"""Replay every read-only page predicate (no click/wait/key/sleep/evidence in its body) on all historical
zzz/starrail frames under one OCR bundle. Input methods raise; image-only controller.

Usage: python scripts/ocr_regression/pages.py <name> <bundle dir>; compare with pages_report.py <a> <b>.
OCR_REGRESSION_SRC=<dir holding another game_hub> replays that code (e.g. `git archive HEAD game_hub`);
OCR_REGRESSION_CAP=.94 caps every OCR score, to see what agreeing re-reads accept when no reading is sure."""
import hashlib, inspect, json, os, sqlite3, sys, textwrap, time
from pathlib import Path
from types import SimpleNamespace

import cv2
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, os.environ.get('OCR_REGRESSION_SRC', str(ROOT)))
CAP = float(os.environ.get('OCR_REGRESSION_CAP', '1'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from simulate import degrade
sys.stdout.reconfigure(encoding='utf-8')
OUT = ROOT / '.tmp' / 'ocr-regression'
OUT.mkdir(parents=True, exist_ok=True)
from maa.controller import CustomController
from maa.pipeline import JOCR
from maa.resource import Resource
from maa.tasker import Tasker
from maa.toolkit import Toolkit
from game_hub.native.session import Session, Word
from game_hub.native.ui import UI
from game_hub.native.config import NativeConfig
from game_hub.native import zzz_daily, zzz, zzz_disc, starrail, disc_reward, reward_screen

name, bundle = sys.argv[1], sys.argv[2]
FORBIDDEN = ('click', '.wait(', 'observe(', 'key', 'swipe', 'sleep', 'hold', 'evidence', 'focus', 'scroll',
             'drag', 'capture', 'write_text', 'open(', 'log(', 'mark', 'Path(')


def predicates(cls):
    out = []
    for attr, fn in inspect.getmembers(cls, inspect.isfunction):
        if attr.startswith('__'):
            continue
        sig = inspect.signature(fn)
        if any(p.default is p.empty for p in list(sig.parameters.values())[1:]):
            continue
        src = textwrap.dedent(inspect.getsource(fn))
        if any(f in src for f in FORBIDDEN):
            continue
        out.append(attr)
    return out


db = sqlite3.connect(f'file:{ROOT}/data/hub.sqlite3?mode=ro', uri=True)
games = dict(db.execute('select id, game from runs'))
configs = {}
for key, value in db.execute("select key, value from settings where key in ('native_zzz','native_starrail')"):
    data = json.loads(value)
    configs[key.removeprefix('native_')] = NativeConfig.model_validate(data.get('config', data))
frames, seen = [], set()
for png in sorted((ROOT / 'data/native-runs').glob('*/*.png')):
    g = games.get(png.parent.name) or ('zzz' if png.name.startswith('zzz') else None)
    if g not in ('zzz', 'starrail'):
        continue
    h = hashlib.sha1(png.read_bytes()).hexdigest()
    if h not in seen:
        seen.add(h)
        frames.append((g, png))

Toolkit.init_option(OUT / 'maa-log', {'logging': False, 'save_draw': False})
cur = {}


class C(CustomController):
    def connect(self): return True
    def request_uuid(self): return 'offline-predicates'
    def get_features(self): return 0
    def screencap(self): return cur['img']


ctl = C(); assert ctl.post_connection().wait().succeeded
res = Resource(); assert res.post_bundle(bundle).wait().succeeded
tasker = Tasker(); assert tasker.bind(res, ctl)


class ReplaySession(Session):
    def __init__(self):
        self.stopping = lambda: False
        self.readonly = True
        self.deadline = time.monotonic() + 10 ** 9
        self.directory = OUT / 'scratch'
        self.tasker = tasker
        self.image = None
        self.last_words = []

    def read(self):
        return self.last_words

    def ocr_region(self, region, threshold=.95):
        return [Word(w.text, w.box, min(w.score, CAP)) for w in Session.ocr_region(self, region, threshold)]

    def check(self, input_action=False):
        if input_action:
            raise RuntimeError('input forbidden')

    def __getattribute__(self, item):
        if item in ('click', 'key', 'swipe', 'hold_key', 'press', 'scroll', 'focus', 'evidence', 'sleep', 'mouse_down', 'mouse_up'):
            raise RuntimeError('forbidden: ' + item)
        return object.__getattribute__(self, item)


session = ReplaySession()
targets = {
    'zzz': [('UI', lambda u: u), ('ZZZDailies', lambda u: zzz_daily.ZZZDailies(u, configs['zzz'])), ('ZZZ', lambda u: zzz.ZZZ(u)),
            ('DiscPort', lambda u: zzz_disc.DiscPort(u, configs['zzz'])),
            ('DiscRewards', lambda u: disc_reward.DiscRewards(SimpleNamespace(u=u, s=u.s)))],
    'starrail': [('UI', lambda u: u), ('StarRail', lambda u: starrail.StarRail(u)),
                 ('RewardScreen', lambda u: reward_screen.RewardScreen(u.s))],
}
classes = {'UI': UI, 'ZZZDailies': zzz_daily.ZZZDailies, 'ZZZ': zzz.ZZZ, 'DiscPort': zzz_disc.DiscPort,
           'DiscRewards': disc_reward.DiscRewards, 'StarRail': starrail.StarRail, 'RewardScreen': reward_screen.RewardScreen}
methods = {k: predicates(v) for k, v in classes.items()}
print({k: len(v) for k, v in methods.items()}, flush=True)
(OUT / 'predicate_methods.json').write_text(json.dumps(methods, ensure_ascii=False, indent=1), encoding='utf-8')
(OUT / 'scratch').mkdir(exist_ok=True)


def summarize(value):
    if isinstance(value, (bool, int, float, str)) or value is None:
        return value
    if isinstance(value, Word):
        return ['W', value.text]
    if isinstance(value, (list, tuple)):
        return [summarize(v) for v in value][:6]
    return type(value).__name__


out = (OUT / f'pages_{name}.jsonl').open('w', encoding='utf-8')
start = time.time()
for i, (g, png) in enumerate(frames):
    img = cv2.imread(str(png))
    if img is None or img.shape[:2] != (1080, 1920):
        continue
    img = degrade(img)
    cur['img'] = img
    r = tasker.post_recognition('OCR', JOCR(threshold=.8), img).wait().get()
    words = [Word(x.text, tuple(x.box), min(x.score, CAP)) for n in (r.nodes if r else []) if n.recognition
             for x in n.recognition.all_results if hasattr(x, 'text')]
    session.image, session.last_words = img, words
    row = {}
    for cname, make in targets[g]:
        ui = UI(session, g, lambda _: None)
        ui.words = words
        try:
            obj = make(ui)
        except Exception as exc:
            row[cname] = 'init:' + type(exc).__name__
            continue
        for m in methods[cname]:
            ui.words = words
            try:
                row[cname + '.' + m] = summarize(getattr(obj, m)())
            except Exception as exc:
                row[cname + '.' + m] = 'E:' + type(exc).__name__ + ':' + str(exc)[:60]
    out.write(json.dumps({'frame': str(png.relative_to(ROOT / 'data/native-runs')), 'r': row}, ensure_ascii=False) + '\n')
    if i % 300 == 0:
        print(name, i, round(time.time() - start), flush=True)
out.close()
print('done', name, round(time.time() - start), flush=True)
