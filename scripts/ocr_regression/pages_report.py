"""Compare two page replays: predicates true under the first bundle but not the second (lost), and gains.
Usage: python scripts/ocr_regression/pages_report.py v4 v6m"""
import json, sys, collections
from pathlib import Path
sys.stdout.reconfigure(encoding='utf-8')
OUT = Path(__file__).resolve().parents[2] / '.tmp' / 'ocr-regression'
a, b = sys.argv[1], sys.argv[2]
A = {r['frame']: r['r'] for r in map(json.loads, open(OUT / f'pages_{a}.jsonl', encoding='utf-8'))}
B = {r['frame']: r['r'] for r in map(json.loads, open(OUT / f'pages_{b}.jsonl', encoding='utf-8'))}


def truthy(v):
    if isinstance(v, str) and v.startswith('E:'):
        return 'E'
    if isinstance(v, str) and v.startswith('init:'):
        return 'init'
    return bool(v)


lost, gained, changed = collections.defaultdict(list), collections.defaultdict(list), collections.defaultdict(list)
positives = collections.Counter()
for f in A:
    for k, va in A[f].items():
        vb = B.get(f, {}).get(k)
        ta, tb = truthy(va), truthy(vb)
        if ta is True:
            positives[k] += 1
        if ta is True and tb is not True:
            lost[k].append((f, va, vb))
        elif tb is True and ta is not True:
            gained[k].append((f, va, vb))
        elif ta is True and tb is True and va != vb:
            changed[k].append((f, va, vb))
print('v4-true predicate results:', sum(positives.values()))
print('lost (v4 true -> v6m not):', sum(map(len, lost.values())), ' gained:', sum(map(len, gained.values())),
      ' both true but different value:', sum(map(len, changed.values())))
for title, d in (('LOST', lost), ('CHANGED', changed), ('GAINED', gained)):
    print('\n==', title)
    for k, v in sorted(d.items(), key=lambda kv: -len(kv[1])):
        print(f'{len(v):3} / {positives[k]:4}  {k}')
        for f, va, vb in v[:3]:
            print('      ', f, '| v4:', str(va)[:80], '| v6m:', str(vb)[:80])
