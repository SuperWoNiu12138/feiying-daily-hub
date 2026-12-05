"""Read-only preview of game_hub/evidence_retention: what a pass would remove from data/native-runs right now.

Removes nothing and opens the database read-only. Full list: .tmp/evidence-retention-plan.json.
Usage: python scripts/evidence-retention-plan.py [cap_gb]
"""
import collections
import json
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from game_hub.evidence_retention import CAP_BYTES, frame_class, plan, validation_ids  # noqa: E402

DATA = ROOT / 'data'
GB = 1024 ** 3
cap = int(float(sys.argv[1]) * GB) if len(sys.argv) > 1 else CAP_BYTES
db = sqlite3.connect(f'file:{DATA}/hub.sqlite3?mode=ro', uri=True)
db.row_factory = sqlite3.Row
runs = [dict(row) for row in db.execute('SELECT id, status, created_at FROM runs')]
active = [row['id'] for row in runs if row['status'] in ('queued', 'running', 'cancelling')]
validation = validation_ids()
result = plan(DATA, runs, validation, time.time(), cap=cap)
removed = result['duplicates'] + result['evicted']
text_bytes = sum(path.stat().st_size for path in (DATA / 'native-runs').rglob('*')
                 if path.is_file() and path.suffix != '.png')

classes = collections.Counter(frame_class(path.name) or 'other' for path in removed)
print(f'runs {len(runs)}, active now {len(active)}, validation runs {len(validation)}, cap {cap / GB:.1f} GB')
print(f'png now {result["png_bytes"] / GB:.2f} GB, other files {text_bytes / GB:.3f} GB (never removed)')
print(f'duplicates {len(result["duplicates"])} frames, {result["duplicate_bytes"] / GB:.2f} GB')
print(f'over cap {len(result["evicted"])} frames, {result["evicted_bytes"] / GB:.2f} GB')
print(f'png after {result["after_bytes"] / GB:.2f} GB, still over cap: {result["over_cap"]}')
print('removed by class', dict(classes))
print('validation frames removed', sum(path.parent.name in validation for path in removed))
out = ROOT / '.tmp' / 'evidence-retention-plan.json'
out.parent.mkdir(exist_ok=True)
out.write_text(json.dumps({'duplicates': [str(p.relative_to(DATA)) for p in result['duplicates']],
                           'evicted': [str(p.relative_to(DATA)) for p in result['evicted']]},
                          ensure_ascii=False, indent=1), encoding='utf-8')
print('list', out)
