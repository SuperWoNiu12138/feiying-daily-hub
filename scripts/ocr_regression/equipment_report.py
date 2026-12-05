"""Score equipment replays against the identity at least two bundles agree on.
Usage: python scripts/ocr_regression/equipment_report.py v4 v6m [...]"""
import json, sys, collections
from pathlib import Path
sys.stdout.reconfigure(encoding='utf-8')
HERE=Path(__file__).resolve().parents[2]/'.tmp'/'ocr-regression'
models=sys.argv[1:]
R={m:{r['frame']:r for r in map(json.loads,(HERE/f'equipment_{m}.jsonl').open(encoding='utf-8'))} for m in models}
for kind in ('zzz','sr'):
    det=[f for f in R[models[0]] if R[models[0]][f]['kind']==kind and any(R[m].get(f,{}).get('detail') for m in models)]
    refs={}
    for f in det:
        c=collections.Counter(R[m][f]['fp'] for m in models if R[m].get(f,{}).get('complete'))
        top=c.most_common(2)
        if top and top[0][1]>=2 and (len(top)==1 or top[1][1]<top[0][1]): refs[f]=top[0][0]
    print(f'\n== {kind}: detail frames {len(det)}, with consensus identity {len(refs)}')
    for m in models:
        ok=wrong=wrong_pass=gate=noid=0; lowconf=[]
        for f in refs:
            r=R[m].get(f,{})
            if r.get('complete'):
                if r['fp']==refs[f]:
                    ok+=1
                    if r['pass']: gate+=1
                    else: lowconf.append(r['confidence'])
                else:
                    wrong+=1; wrong_pass+=bool(r.get('pass'))
            else: noid+=1
        print(f'{m:4} identity correct {ok}/{len(refs)}  wrong {wrong} (of which passed gate {wrong_pass})  unread {noid}  | correct&passed .95 gate {gate}  correct-but-below-gate {len(lowconf)} min {min(lowconf) if lowconf else "-"}')
