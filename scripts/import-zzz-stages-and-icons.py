"""Import factual stage/drop metadata and remote icon references, never user data."""
import argparse
import hashlib
import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

import httpx
import yaml

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'assets' / 'native' / 'catalog'
REVISION = '6c508b543dc0341b80f4d42f494553c726055e9c'
GUIDE_PATH = 'assets/game_data/compendium_data.yml'
SR_REVISION = 'dbe8cdfcfb0bf657b9fe1cf92d5537f118ccb487'
SR_BASE = f'https://raw.githubusercontent.com/Mar-7th/StarRailRes/{SR_REVISION}/'
ZZZ_LIVE = '3.4'  # Nanoka manifest.json zzz.live, checked 2026-12-02 (3.2 is no longer served)
# Released drive-disc stages the pinned guide does not list yet. Each keeps the ID the guide would give it, so a later
# guide that lists it under the same name replaces this entry without a duplicate or a changed saved target.
ZZZ_SUPPLEMENTS = [
    {'mission_type_name':'扈从与私兵', 'mission_type_name_display':'星之碑 赤翼夜曲',
     'source':'绝区零 3.4「长日终尽」官方更新公告：区域巡防新增「扈从与私兵」，掉落星之碑、赤翼夜曲（巴哈姆特转载 '
              'https://forum.gamer.com.tw/C.php?bsn=74860&snA=11338&tnum=1，繁体「扈從與私兵」）',
     'checked_at':'2026-12-02', 'live_verified':False},
]
URLS = {
    'zzz-sets': f'https://static.nanoka.cc/zzz/{ZZZ_LIVE}/equipment.json',
    'zzz-items': f'https://static.nanoka.cc/zzz/{ZZZ_LIVE}/zh/item.json',
    'sr-sets': SR_BASE + 'index_new/cn/relic_sets.json',
    'sr-items': SR_BASE + 'index_new/cn/items.json',
}
# Stage display labels and released material names use different terminology.
SKILL_ITEMS = {'刚性测试':'100130', '升温测试':'100131', '冰结测试':'100132',
               '电流测试':'100133', '共鸣测试':'100135', '风切测试':'100136', '琢光测试':'100137'}
BASIC_ITEMS = {'调查专项':'300003', '音擎专项':'301003', '赏金专项':'10', '镀剂专项':'302003'}
SR_DROP_ERRATA = {'盗贼公园塔利亚':'盗贼公国塔利亚', '重盾苦旅的司铎':'重循苦旅的司铎',
                  '机芯戏梦的钟表匠':'机心戏梦的钟表匠', '净庭宗教的圣骑士':'净庭教宗的圣骑士'}
# Same-region shadows cannot be disambiguated by the material's source region.
SR_SHADOW_ITEMS = {'锋芒之形':'110401', '燔灼之形':'110412', '霜晶之形':'110403',
                   '今宵之形':'110425', '弦音之形':'110427', '鸣雷之形':'110434'}
SR_REGION_ERRATA = {'麟渊境':'鳞渊境', '铆钉阵':'铆钉镇', '廻星港':'迴星港',
                    '苏乐达TM热砂海选会场':'苏乐达™热砂海选会场'}


def icon(game, item, label):
    path = item['icon']
    if game == 'zzz':
        basename = Path(path).stem
        if not re.fullmatch(r'[\w.&-]+', basename):
            raise ValueError('Unexpected ZZZ icon path: ' + path)
        url = f'https://static.nanoka.cc/assets/zzz/{quote(basename)}.webp'
    else:
        if not re.fullmatch(r'icon/(relic|item)/[\w.-]+\.png', path):
            raise ValueError('Unexpected StarRail icon path: ' + path)
        url = SR_BASE + path
    return {'url':url, 'label':label}


def build_zzz(raw, sets, items):
    stages = []
    supplied = []
    for tab in yaml.safe_load(raw):
        if tab['tab_name'] != '训练':
            continue
        for section in tab.get('category_list', []):
            if section['category_name'] == '实战模拟室':
                for kind in section['mission_type_list']:
                    category = kind['mission_type_name']
                    if category not in ('基础材料','代理人晋升','音擎改装','代理人技能'):
                        continue
                    for mission in kind['mission_list']:
                        name = mission['mission_name']
                        display = mission.get('mission_name_display', name)
                        if category == '基础材料':
                            ids = [BASIC_ITEMS[name]]
                        elif category == '代理人技能':
                            ids = [SKILL_ITEMS[name]]
                        else:
                            suffix = '认证章' if category == '代理人晋升' else '组件'
                            prefix = '高阶' if category == '代理人晋升' else '特化型'
                            matches = [key for key,item in items.items()
                                       if item['name'] == prefix+display+suffix]
                            if len(matches) != 1:
                                raise ValueError('Material identity is not unique: ' + name)
                            ids = matches
                        drops = [{'id':key, 'name':items[key]['name']} for key in ids]
                        value = ('zzz:skill:heating-test' if name == '升温测试' else
                                 'zzz:material:' + hashlib.sha256((category+'\n'+name).encode()).hexdigest()[:16])
                        stages.append({'value':value, 'name':name,
                                       'category':'技能材料' if category == '代理人技能' else category,
                                       'region':'实战模拟室', 'drops':' '.join(d['name'] for d in drops),
                                       'drop_items':drops, 'power':60,
                                       'navigation_supported':name == '升温测试',
                                       'navigation':{'tab':'训练','section':'实战模拟室',
                                                     'card':category + ('|技能材料' if category == '代理人技能' else '')}})
            elif section['category_name'] == '区域巡防':
                listed = {m['mission_type_name'] for m in section['mission_type_list']}
                supplements = [m for m in ZZZ_SUPPLEMENTS if m['mission_type_name'] not in listed]
                supplied += [m['mission_type_name'] for m in supplements]
                for mission in section['mission_type_list'] + supplements:
                    if mission['mission_type_name'] == '代理人方案培养':
                        continue
                    names = mission['mission_type_name_display'].split()
                    drops = []
                    for name in names:
                        matches = [key for key,item in sets.items() if item['zh']['name'].strip() == name]
                        if len(matches) != 1:
                            raise ValueError('Released drive-disc identity is not unique: ' + name)
                        drops.append({'id':matches[0], 'name':name})
                    if len(drops) != 2:
                        raise ValueError('Expected two drive-disc drops')
                    name = mission['mission_type_name']
                    stages.append({'value':'zzz:disc:'+hashlib.sha256(name.encode()).hexdigest()[:16],
                                   'name':name, 'category':'驱动盘', 'region':'区域巡防',
                                   'drops':' '.join(names), 'drop_sets':drops, 'power':60,
                                   'navigation_supported':False,
                                   'navigation':{'tab':'训练','section':'区域巡防','card':name}})
    discs = [s for s in stages if s['category'] == '驱动盘']
    if len(stages) - len(discs) != 25 or len({s['value'] for s in stages}) != len(stages):
        raise ValueError('Expected 25 material stages and unique stage IDs')
    if {d['id'] for s in discs for d in s['drop_sets']} != set(sets):
        raise ValueError('Drive-disc stages do not cover the released set catalog')
    added = [s for s in discs if s['name'] in supplied]
    return {'schema':1, 'game':'zzz', 'version':ZZZ_LIVE,
            'notice':f'目录收录正式版 {ZZZ_LIVE} 的 25 个常规材料本、{len(discs)} 个驱动盘本'
                     + ('（' + '、'.join('「'+s['name']+'」' for s in added) + ' 名称取自官方更新公告，未经实机核对）' if added else '')
                     + '；不含专业挑战室、周常和高难。驱动盘消耗仍待实机读回。',
            'stages':stages,
            'supplements':[{'value':s['value'], **{k:m[k] for k in ('source','checked_at','live_verified')}}
                           for s in added for m in ZZZ_SUPPLEMENTS if m['mission_type_name'] == s['name']]}


def build_icons(sr, zzz, sr_sets, sr_items, zzz_sets, zzz_items):
    catalogs = {game:json.loads((OUT/(game+'.json')).read_text(encoding='utf-8'))
                for game in ('starrail','zzz')}
    equipment = {}
    for game, source in [('starrail',sr_sets), ('zzz',zzz_sets)]:
        equipment[game] = {}
        for entry in catalogs[game]['sets']:
            item = source[entry['id']]
            name = item['name'] if game == 'starrail' else item['zh']['name'].strip()
            if name != entry['value']:
                raise ValueError('Existing equipment name/ID mismatch: '+entry['value'])
            equipment[game][entry['id']] = icon(game,item,name)
    stages = {'starrail':{}, 'zzz':{}}
    for stage in sr['stages']:
        if stage['category'] in ('侵蚀隧洞','饰品提取'):
            drops = stage['drops']
            for old,new in SR_DROP_ERRATA.items():
                drops = drops.replace(old,new)
            found = [equipment['starrail'][s['id']] for s in catalogs['starrail']['sets']
                     if s['value'] in drops]
            if len(found) != 2:
                raise ValueError('Expected two exact StarRail set mappings: '+stage['name'])
        else:
            if stage['category'] == '拟造花萼（金）':
                key = {'回忆之蕾':'213','以太之蕾':'223','藏珍之蕾':'2'}[stage['name']]
                candidates = [sr_items[key]]
            elif stage['category'] == '凝滞虚影' and stage['name'] in SR_SHADOW_ITEMS:
                candidates = [sr_items[SR_SHADOW_ITEMS[stage['name']]]]
            else:
                subtype = 'TracePath' if stage['category'] == '拟造花萼（赤）' else 'AvatarRank'
                region = SR_REGION_ERRATA.get(stage['region'],stage['region'])
                source = ('拟造花萼' if subtype == 'TracePath' else '凝滞虚影') + '【'+region+'】'
                candidates = [v for v in sr_items.values()
                              if v['sub_type'] == subtype and source in v.get('come_from',[])]
                if candidates:
                    rarity = max(v['rarity'] for v in candidates)
                    candidates = [v for v in candidates if v['rarity'] == rarity]
            found = [icon('starrail',v,v['name']) for v in candidates] if len(candidates) == 1 else []
        stages['starrail'][stage['value']] = found
    for stage in zzz['stages']:
        if stage['category'] == '驱动盘':
            found = [equipment['zzz'][d['id']] for d in stage['drop_sets']]
        else:
            found = [icon('zzz',zzz_items[d['id']],d['name']) for d in stage['drop_items']]
        stages['zzz'][stage['value']] = found
    return {'schema':1, 'delivery':'remote-references',
            'notice':'图标引用公开资料源，需联网加载；不发送配置或页面来源，加载失败仍保留名称。图标展示对应掉落套装／材料，不是导航或战斗校准证明。',
            'equipment':equipment, 'stages':stages}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--checkout',type=Path,required=True,help='a git clone of ZenlessZoneZero-OneDragon')
    parser.add_argument('--accept-source-update',action='store_true',
                        help='Explicitly accept changed source bytes at the pinned URLs')
    args = parser.parse_args()
    raw = subprocess.check_output(['git','-C',str(args.checkout),'show',REVISION+':'+GUIDE_PATH])
    manifest_path = OUT/'stage-icon-sources.json'
    previous = json.loads(manifest_path.read_text(encoding='utf-8')) if manifest_path.exists() else {}
    expected = {s['url']:s['sha256'] for s in previous.get('downloads',[])}
    downloads = []
    data = {}
    with httpx.Client(timeout=45,follow_redirects=True,headers={'User-Agent':'Mozilla/5.0'}) as client:
        for key,url in URLS.items():
            response = client.get(url)
            response.raise_for_status()
            content = response.content
            digest = hashlib.sha256(content).hexdigest()
            if url in expected and expected[url] != digest and not args.accept_source_update:
                raise ValueError('Pinned source changed; review before --accept-source-update: '+url)
            downloads.append({'url':url,'sha256':digest,'bytes':len(content)})
            data[key] = json.loads(content)
    zzz = build_zzz(raw,data['zzz-sets'],data['zzz-items'])
    sr = json.loads((OUT/'starrail-stages.json').read_text(encoding='utf-8'))
    icons = build_icons(sr,zzz,data['sr-sets'],data['sr-items'],data['zzz-sets'],data['zzz-items'])
    manifest = {'schema':1, 'zzz_live_version':ZZZ_LIVE, 'version_reference':'https://static.nanoka.cc/manifest.json',
                'version_verified_at':'2026-12-02', 'downloads':downloads,
                'starrail_shadow_mapping':{'reference':'https://honkai-star-rail.fandom.com/wiki/Stagnant_Shadow',
                                          'verified_at':'2026-10-18','items':SR_SHADOW_ITEMS,
                                          'note':'Specific stage reward identity, not region-only inference. 鸣雷之形 source region is stale; this display mapping does not change navigation.'},
                'guide':{'repository':'https://github.com/OneDragon-Anything/ZenlessZoneZero-OneDragon',
                         'revision':REVISION,'path':GUIDE_PATH,
                         'sha256':hashlib.sha256(raw).hexdigest(),'license':'GPL-3.0'}}
    zzz['sources'] = manifest
    for name,value in [('zzz-stages',zzz), ('catalog-icons',icons), ('stage-icon-sources',manifest)]:
        value['imported_at'] = datetime.now(timezone.utc).date().isoformat()
        dest = OUT/(name+'.json')
        temporary = dest.with_suffix('.tmp')
        temporary.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        temporary.replace(dest)
    missing = [s['value'] for s in sr['stages'] if not icons['stages']['starrail'][s['value']]]
    print(f'Imported {len(zzz["stages"])} ZZZ stages; icon references: '
          f'{len(icons["equipment"]["starrail"])} relic sets, {len(icons["equipment"]["zzz"])} disc sets')
    print('StarRail stages without an exact sourced material match:', missing)


if __name__ == '__main__':
    main()
