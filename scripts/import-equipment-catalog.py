"""Build offline option catalogs from pinned public data; never reads user config."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'assets' / 'native' / 'catalog'
REVISIONS = {
    'starrail': ('Mar-7th/StarRailRes', 'dbe8cdfcfb0bf657b9fe1cf92d5537f118ccb487'),
    'zzz': ('EnkaNetwork/API-docs', '20f2a252183db70a06bcd4efe80e3ec1e4a45492'),
    'optimizer': ('frzyc/genshin-optimizer', '05c370688e1acb500e7eb92e1c737d48150ab595'),
}


def options(values):
    return [{'value': v, 'label': v.replace('%', '（百分比）') if v.endswith('%') else v} for v in dict.fromkeys(values)]


def build(fetch, revisions=REVISIONS):
    def read(source, path):
        return json.loads(fetch(source, path))

    props = read('starrail', 'index_new/cn/properties.json')
    def sr_stat(key):
        prop = props[key]
        return prop['name'] + ('%' if key in ('HPAddedRatio', 'AttackAddedRatio', 'DefenceAddedRatio') else '')

    sets = read('starrail', 'index_new/cn/relic_sets.json')
    relics = read('starrail', 'index_new/cn/relics.json')
    mains = read('starrail', 'index_new/cn/relic_main_affixes.json')
    subs = read('starrail', 'index_new/cn/relic_sub_affixes.json')
    slots = {'HEAD': '头部', 'HAND': '手部', 'BODY': '躯干', 'FOOT': '脚部', 'NECK': '位面球', 'OBJECT': '连结绳'}
    sr_slots = []
    for key, name in slots.items():
        item = next(v for v in relics.values() if v['type'] == key and v['rarity'] == 5)
        sr_slots.append({'value': name, 'label': name, 'group': '遗器' if key in ('HEAD','HAND','BODY','FOOT') else '位面饰品',
                         'mains': [sr_stat(v['property']) for v in mains[item['main_affix_id']]['affixes'].values()]})
    sr_sets = []
    for key, item in sets.items():
        types = {v['type'] for v in relics.values() if v['set_id'] == key}
        if not types:
            continue
        sr_sets.append({'id': key, 'value': item['name'].strip(), 'label': item['name'].strip(),
                        'group': '遗器' if 'HEAD' in types else '位面饰品'})
    sr = {'sets': sr_sets, 'slots': sr_slots, 'substats': options(sr_stat(v['property']) for v in subs['5']['affixes'].values())}

    equipment = read('zzz', 'store/zzz/equipments.json')
    loc = read('zzz', 'store/zzz/locs.json')['zh-cn']
    source = fetch('optimizer', 'libs/zzz/consts/src/disc.ts').decode('utf-8')
    # Parse only literal stat lists. Fail closed if upstream changes the structure.
    def literal_list(name):
        section = re.search(r'export const ' + name + r' = \[(.*?)\] as const', source, re.S)
        if section is None:
            raise ValueError('Upstream disc definition changed: ' + name)
        return re.findall(r"'([^']+)'", section[1])
    mapping = {'hp':'生命值','atk':'攻击力','def':'防御力','hp_':'生命值%','atk_':'攻击力%','def_':'防御力%',
               'crit_':'暴击率','crit_dmg_':'暴击伤害','anomProf':'异常精通','pen':'穿透值','pen_':'穿透率',
               'anomMas_':'异常掌控','impact_':'冲击力','enerRegen_':'能量自动回复',
               'electric_dmg_':'电属性伤害加成','fire_dmg_':'火属性伤害加成','ice_dmg_':'冰属性伤害加成',
               'physical_dmg_':'物理伤害加成','ether_dmg_':'以太伤害加成','wind_dmg_':'风属性伤害加成'}
    elements = literal_list('allElementalDmgMainStatKeys')
    block = re.search(r'export const discSlotToMainStatKeys[^=]*= \{(.*?)\n\}', source, re.S)
    if block is None:
        raise ValueError('Upstream disc slot definition changed')
    zslots = []
    for slot, text in re.findall(r"'(\d)': \[(.*?)\]", block[1]):
        keys = re.findall(r"'([^']+)'", text)
        if '...allElementalDmgMainStatKeys' in text:
            keys += elements
        zslots.append({'value': slot, 'label': f'{slot} 号盘', 'group': '驱动盘', 'mains': [mapping[k] for k in keys]})
    if len(zslots) != 6:
        raise ValueError('Expected six disc slots')
    zzz = {'sets': [{'id': key, 'value': loc[item['Name']].strip(), 'label': loc[item['Name']].strip(), 'group':'驱动盘'}
                    for key, item in equipment['Suits'].items()], 'slots': zslots,
           'substats': options(mapping[k] for k in literal_list('allDiscSubStatKeys'))}
    for game, catalog in [('starrail', sr), ('zzz', zzz)]:
        catalog.update(game=game, schema=1, imported_at=datetime.now(timezone.utc).date().isoformat(),
                       sources=[{'repository': 'https://github.com/'+revisions[s][0], 'revision': revisions[s][1]}
                                for s in ([game] if game == 'starrail' else [game, 'optimizer'])])
        catalog['mains'] = options(v for slot in catalog['slots'] for v in slot['mains'])
        assert len(catalog['sets']) >= 20 and all(o['value'] for o in catalog['sets'])
    return {'starrail': sr, 'zzz': zzz}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name, (_, revision) in REVISIONS.items():
        parser.add_argument('--'+name+'-revision', default=revision)
    args = parser.parse_args()
    revisions = {k: (repo, getattr(args, k+'_revision')) for k, (repo, _) in REVISIONS.items()}
    if any(not re.fullmatch('[0-9a-f]{40}', rev) for _, rev in revisions.values()):
        parser.error('Use immutable 40-character commit IDs')
    manifest = []
    def fetch(source, path):
        repo, revision = revisions[source]
        url = f'https://raw.githubusercontent.com/{repo}/{revision}/{path}'
        data = urllib.request.urlopen(url, timeout=40).read()
        manifest.append({'url':url, 'sha256':hashlib.sha256(data).hexdigest(), 'bytes':len(data)})
        return data
    catalogs = build(fetch, revisions)
    licenses = {'StarRailRes-AGPL-3.0.txt':fetch('starrail', 'LICENSE'), 'genshin-optimizer-LICENSE.txt':fetch('optimizer', 'LICENSE')}
    OUT.mkdir(parents=True, exist_ok=True)
    # All parsing/downloads succeed before changing the shipped snapshot.
    for game, catalog in catalogs.items():
        dest = OUT / (game+'.json')
        temporary = dest.with_suffix('.tmp')
        temporary.write_text(json.dumps(catalog, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
        temporary.replace(dest)
        print(game, len(catalog['sets']), 'sets', len(catalog['substats']), 'substats')
    (OUT/'manifest.json').write_text(json.dumps(manifest, indent=2)+'\n', encoding='utf-8')
    for name, data in licenses.items():
        (OUT/name).write_bytes(data)


if __name__ == '__main__':
    main()
