"""Compare an equipment replay against a reference replay of the same frames (e.g. a simulated lower resolution
against the frames as captured). Usage: python scripts/ocr_regression/equipment_vs.py <reference> <candidate>"""
import collections, json, sys
from pathlib import Path
sys.stdout.reconfigure(encoding='utf-8')
OUT = Path(__file__).resolve().parents[2] / '.tmp' / 'ocr-regression'
ref_name, cand_name = sys.argv[1], sys.argv[2]
load = lambda n: {r['frame']: r for r in map(json.loads, (OUT / f'equipment_{n}.jsonl').open(encoding='utf-8'))}
ref, cand = load(ref_name), load(cand_name)
for kind in ('zzz', 'sr'):
    frames = [f for f, r in ref.items() if r['kind'] == kind and r.get('pass')]
    c = collections.Counter()
    bad = []
    for f in frames:
        r = cand.get(f, {})
        if not r.get('detail'):
            c['detail page not recognized'] += 1
        elif r.get('complete') and r['fp'] != ref[f]['fp']:
            c['WRONG identity' + (' (passed gate!)' if r.get('pass') else ' (below gate)')] += 1
            bad.append((f, ref[f]['item'], r['item']))
        elif r.get('pass'):
            c['same identity, passed'] += 1
        else:
            c['same/unread, below gate -> review'] += 1
    print(f'== {kind}: {len(frames)} frames passed the .95 gate in {ref_name}; in {cand_name}: {dict(c)}')
    for f, a, b in bad[:5]:
        print('   ', f, '\n      ref ', a, '\n      cand', b)
