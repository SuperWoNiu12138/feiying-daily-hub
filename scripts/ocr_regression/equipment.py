"""Equipment-detail replay: full read chain (OCR -> refine -> parse) on historical frames per OCR bundle.

Usage: python scripts/ocr_regression/equipment.py name=<bundle dir> [name=<bundle dir> ...]
A bundle is a Maa resource dir with model/ocr and pipeline (assets/native is the installed one).
Image-only controller; never sends game input. Results: .tmp/ocr-regression/equipment_<name>.jsonl"""
import hashlib, json, re, sqlite3, sys, time
from pathlib import Path
from types import SimpleNamespace

import cv2
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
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

from game_hub.native.session import Word, Attention
from game_hub.native.ui import UI
from game_hub.native.disc_reward import DiscRewards
from game_hub.native.disc_reader import refine_disc_words, parse_disc
from game_hub.native.reward_screen import RewardScreen
from game_hub.native.relic_reader import refine_detail_words, parse_relic

MODELS = dict(a.split('=', 1) for a in sys.argv[1:])
only = list(MODELS)

db = sqlite3.connect(f'file:{ROOT}/data/hub.sqlite3?mode=ro', uri=True)
games = dict(db.execute('select id, game from runs'))
frames, seen = [], set()
for png in sorted((ROOT / 'data/native-runs').glob('*/*.png')):
    name, run = png.name, png.parent.name
    game = games.get(run)
    name = re.sub(r'^acct\d+-', '', name)  # multi-account runs prefix every frame
    if re.match(r'zzz-disc-(item|mark)', name) or (name.startswith('attention') and game == 'zzz'):
        kind = 'zzz'
    elif name.startswith('relic-') or (name.startswith('attention') and game == 'starrail'):
        kind = 'sr'
    else:
        continue
    digest = hashlib.sha1(png.read_bytes()).hexdigest()
    if digest in seen:
        continue
    seen.add(digest)
    frames.append((kind, png))
print('frames', len(frames), {k: sum(1 for f in frames if f[0] == k) for k in ('zzz', 'sr')}, flush=True)

Toolkit.init_option(OUT / 'maa-log', {'logging': False, 'save_draw': False})
current = {'img': None}


class ImageController(CustomController):
    def connect(self): return True
    def request_uuid(self): return 'offline-bench'
    def get_features(self): return 0
    def screencap(self): return current['img']


controller = ImageController()
assert controller.post_connection().wait().succeeded


def evaluate(tasker, kind, img):
    def ocr(params):
        result = tasker.post_recognition('OCR', params, img).wait().get()
        return [Word(r.text, tuple(r.box), r.score) for node in (result.nodes if result else []) if node.recognition
                for r in node.recognition.all_results if hasattr(r, 'text')]

    def read_region(rect, threshold=.95):
        x, y, x2, y2 = rect
        return ocr(JOCR(roi=(x, y, x2 - x, y2 - y), only_rec=True, threshold=threshold))

    t = time.perf_counter()
    words = ocr(JOCR(threshold=.8))
    elapsed = time.perf_counter() - t
    session = SimpleNamespace(image=img, ocr_region=read_region, directory=OUT / 'scratch', last_words=words,
                              evidence=lambda *a: None, sleep=lambda *a: None)
    out = {'secs': round(elapsed, 3), 'nwords': len(words), 'mean_score': round(sum(w.score for w in words) / len(words), 4) if words else 0}
    try:
        if kind == 'zzz':
            ui = UI(session, 'zzz', lambda _: None)
            ui.words = words
            rewards = DiscRewards(SimpleNamespace(u=ui, s=session))
            if not rewards.detail():
                return {**out, 'detail': False}
            locked, lock_ok = rewards.icon_state('lock')
            discarded, discard_ok = rewards.icon_state('discard')
            refined, _ = refine_disc_words(words, read_region, img)
            item = parse_disc(refined, locked=locked, discarded=discarded, states_reliable=lock_ok and discard_ok)
        else:
            screen = RewardScreen(session)
            screen.u.words = words
            if screen.detail_title() in (None, '信用点'):
                return {**out, 'detail': False}
            refined, _ = refine_detail_words(words, img, read_region)
            screen.u.words = refined
            locked, lock_ok = screen.icon_state('lock')
            discarded, discard_ok = screen.icon_state('discard')
            item = parse_relic(refined, locked=locked, discarded=discarded, states_reliable=lock_ok and discard_ok)
        d = item.model_dump()
        return {**out, 'detail': True, 'pass': bool(item.complete and item.confidence >= .95), 'complete': item.complete,
                'confidence': round(item.confidence, 4), 'fp': item.fingerprint[:12],
                'item': {k: d.get(k) for k in ('set_name', 'slot', 'main', 'subs', 'locked', 'discarded')}}
    except Attention as exc:
        return {**out, 'detail': True, 'pass': False, 'error': str(exc)}


(OUT / 'scratch').mkdir(exist_ok=True)
for model in only:
    resource = Resource()
    assert resource.post_bundle(MODELS[model]).wait().succeeded, model
    tasker = Tasker()
    assert tasker.bind(resource, controller)
    out_path = OUT / f'equipment_{model}.jsonl'
    with out_path.open('w', encoding='utf-8') as fh:
        start = time.time()
        for i, (kind, png) in enumerate(frames):
            img = cv2.imread(str(png))
            if img is None or img.shape[:2] != (1080, 1920):
                continue
            img = degrade(img)
            current['img'] = img
            row = {'frame': str(png.relative_to(ROOT / 'data/native-runs')), 'kind': kind, **evaluate(tasker, kind, img)}
            fh.write(json.dumps(row, ensure_ascii=False) + '\n')
            if i % 50 == 0:
                print(model, i, '/', len(frames), round(time.time() - start), 's', flush=True)
    print('done', model, round(time.time() - start), 's', flush=True)
