"""Extract a standalone, attributed stage snapshot; no upstream runtime imports."""
import argparse
import hashlib
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
SOURCE = 'assets/game_data/interastral_peace_guide_data.yml'
SUPPORTED = {'饰品提取', '拟造花萼（金）', '拟造花萼（赤）', '凝滞虚影', '侵蚀隧洞'}


def extract(raw):
    stages = []
    for tab in yaml.safe_load(raw):
        if tab['tab_name'] != '生存索引':
            continue
        for category in tab.get('category_list', []):
            kind = category['category_name']
            if kind not in SUPPORTED:
                continue
            for mission in category.get('mission_list', []):
                name, region = mission['mission_name'], mission.get('region_name', '')
                identity = '\n'.join((kind, name, region)).encode('utf-8')
                stages.append({'value': 'sr:' + hashlib.sha256(identity).hexdigest()[:16],
                               'name': name, 'category': kind, 'region': region,
                               'drops': mission.get('display_name', name), 'power': mission['power']})
    if not stages or len({s['value'] for s in stages}) != len(stages):
        raise ValueError('Empty catalog or duplicate stage identity')
    return stages


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--checkout', type=Path, required=True, help='a git clone of StarRailOneDragon')
    args = parser.parse_args()
    revision = subprocess.check_output(['git', '-C', str(args.checkout), 'rev-parse', 'HEAD'], text=True).strip()
    # Read the committed blob, not a potentially edited working-tree file.
    raw = subprocess.check_output(['git', '-C', str(args.checkout), 'show', revision+':'+SOURCE])
    catalog = {'schema':1, 'game':'starrail', 'imported_at':datetime.now(timezone.utc).date().isoformat(),
               'stages':extract(raw), 'source':{'repository':'https://github.com/OneDragon-Anything/StarRailOneDragon',
                    'revision':revision, 'path':SOURCE, 'sha256':hashlib.sha256(raw).hexdigest(), 'license':'GPL-3.0'}}
    supplements = json.loads((ROOT/'assets/native/catalog/starrail-stage-supplements.json').read_text(encoding='utf-8'))
    for entry in supplements['stages']:
        identity = '\n'.join((entry['category'], entry['name'], entry['region'])).encode('utf-8')
        value = entry.get('value') or 'sr:' + hashlib.sha256(identity).hexdigest()[:16]
        stage = {**entry, 'value':value}
        existing = next((i for i,s in enumerate(catalog['stages']) if s['value'] == value or
                         (s['category'],s['name'],s['region']) == (entry['category'],entry['name'],entry['region'])), None)
        if existing is None:
            catalog['stages'].append(stage)
        else:
            catalog['stages'][existing] = stage
    catalog['supplement_source'] = 'starrail-stage-supplements.json'
    dest = ROOT/'assets/native/catalog/starrail-stages.json'
    temporary = dest.with_suffix('.tmp')
    temporary.write_text(json.dumps(catalog, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    temporary.replace(dest)
    print('Imported', len(catalog['stages']), 'stage options')


if __name__ == '__main__':
    main()
