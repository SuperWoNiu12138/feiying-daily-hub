"""StarRail settlement replay: the text anchors and the first-card location on every saved settlement frame, and
that no opened relic detail is taken for the settlement page. No OCR run, no window, no input: words come from
each frame's evidence json, which also lets packages without the frame (diagnostic bundles) be replayed.

Usage: python scripts/ocr_regression/settlement.py <name> [extra evidence dir ...]
Results: .tmp/ocr-regression/settlement_<name>.json"""
import collections, json, sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding='utf-8')
from game_hub.native.reward_screen import RewardScreen, first_reward_card
from game_hub.native.session import Attention, Word, read_image

OUT = ROOT / '.tmp' / 'ocr-regression'
OUT.mkdir(parents=True, exist_ok=True)
NAME, EXTRA = sys.argv[1], sys.argv[2:]


def load_words(path):
    try:
        words = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    if not isinstance(words, list) or not all(isinstance(w, dict) and 'box' in w and 'text' in w for w in words):
        return None
    return [Word(w['text'], tuple(w['box']), w.get('score', 1)) for w in words]


def page(words):
    screen = RewardScreen(SimpleNamespace(read=lambda: words, sleep=lambda _: None))
    screen.u.read()
    detail = screen.detail_title()
    if detail:
        return 'detail'
    try:
        screen.assert_settlement()
        return 'settlement'
    except Attention:
        return 'other'


rows = []
for root in [ROOT / 'data' / 'native-runs', *map(Path, EXTRA)]:
    for sidecar in sorted(root.rglob('*.json')):
        words = load_words(sidecar)
        if words is None:
            continue
        kind = page(words)
        if kind == 'other':
            continue
        row = {'file': str(sidecar.relative_to(root)), 'root': root.name, 'page': kind}
        png = sidecar.with_suffix('.png')
        if kind == 'settlement':
            image = read_image(png) if png.is_file() else None
            if image is None:
                row['first_card'] = 'no-frame'
            else:
                try:
                    row['first_card'] = list(first_reward_card(image).box)
                except Attention as exc:
                    row['first_card'] = 'attention: ' + str(exc)
        rows.append(row)

(OUT / f'settlement_{NAME}.json').write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding='utf-8')
print('pages', collections.Counter(r['page'] for r in rows))
print('first card', collections.Counter(str(r.get('first_card')) for r in rows if r['page'] == 'settlement').most_common())
for row in rows:
    if row['page'] == 'settlement' and str(row.get('first_card')).startswith('attention'):
        print(row['file'], row['first_card'])
