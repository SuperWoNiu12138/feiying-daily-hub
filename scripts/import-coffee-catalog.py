"""Extract attributed coffee names from a ZenlessZoneZero-OneDragon git checkout (--checkout PATH)."""
import argparse
import hashlib
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
SOURCE = 'assets/game_data/coffee_data.yml'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--checkout', type=Path, required=True, help='a git clone of ZenlessZoneZero-OneDragon')
    checkout = parser.parse_args().checkout
    revision = subprocess.check_output(['git', '-C', str(checkout), 'rev-parse', 'HEAD'], text=True).strip()
    raw = subprocess.check_output(['git', '-C', str(checkout), 'show', revision+':'+SOURCE])
    data = yaml.safe_load(raw)
    scheduled = {name for day in data['schedule'] for name in day['coffee_list']}
    drinks = [{'value': row['coffee_name'], 'label': row['coffee_name'],
               'group': '常规饮品' if row['coffee_name'] in scheduled else ('活动饮品' if row.get('extra') else '其他目录饮品')}
              for row in data['coffee_list']]
    assert drinks and len(drinks) == len({d['value'] for d in drinks})
    catalog = {'game':'zzz', 'imported_at':datetime.now(timezone.utc).date().isoformat(), 'drinks':drinks,
               'source':{'repository':'https://github.com/OneDragon-Anything/ZenlessZoneZero-OneDragon',
                         'revision':revision, 'path':SOURCE, 'sha256':hashlib.sha256(raw).hexdigest(), 'license':'GPL-3.0'}}
    (ROOT/'assets/native/catalog/zzz-coffee.json').write_text(json.dumps(catalog, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    license_data = subprocess.check_output(['git', '-C', str(checkout), 'show', revision+':LICENSE'])
    (ROOT/'assets/native/licenses/ZenlessZoneZero-OneDragon-GPL-3.0.txt').write_bytes(license_data)
    print('Imported', len(drinks), 'coffee options')


if __name__ == '__main__':
    main()
