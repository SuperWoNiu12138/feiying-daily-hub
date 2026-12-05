import hashlib
import json
from pathlib import Path
import runpy
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.parse import urlparse

import pytest
import yaml
from fastapi.testclient import TestClient

from game_hub.app import create_app
from game_hub.native.adapter import NativeAdapter
from game_hub.native.catalog_icons import icon_catalog
from game_hub.native.config import NativeCatalog, NativeConfig
from game_hub.native.equipment_catalog import equipment_catalog
from game_hub.native.session import Attention
from game_hub.native.stages import stage_catalog
from game_hub.native.zzz import ZZZ
from game_hub.native.zzz_power import navigation_preflight, stage_catalog as zzz_catalog
from game_hub.service import Hub
from game_hub.store import Store

ROOT = Path(__file__).resolve().parents[1]
IMPORTER = runpy.run_path(str(ROOT/'scripts/import-zzz-stages-and-icons.py'))


def test_every_stage_and_equipment_option_has_its_game_sourced_icon():
    for game, catalog in [('starrail',stage_catalog()), ('zzz',zzz_catalog())]:
        sets = equipment_catalog(game)['sets']
        assert len(sets) == (62 if game=='starrail' else 32)
        assert len(catalog['stages']) == (95 if game=='starrail' else 41)
        assert '联网' in catalog['icon_notice']
        for option in sets:
            image = option['icon']
            assert image['label'] == option['value']
            assert urlparse(image['url']).scheme == 'https'
            assert urlparse(image['url']).hostname == ('raw.githubusercontent.com' if game=='starrail' else 'static.nanoka.cc')
        for stage in catalog['stages']:
            assert stage['icons'], stage
            assert len(stage['icons']) == (2 if stage['category'] in ('侵蚀隧洞','饰品提取','驱动盘') else 1)
        if game == 'zzz':
            assert {d['id'] for s in catalog['stages'] for d in s.get('drop_sets',[])} == {s['id'] for s in sets}
    assert next(s for s in stage_catalog()['stages'] if s['name']=='今宵之形')['icons'][0]['label']=='一杯酩酊的时代'
    assert next(s for s in stage_catalog()['stages'] if s['name']=='弦音之形')['icons'][0]['label']=='一曲合弦的幻景'


def test_zzz_importer_reproduces_stable_identities_and_requires_exact_released_drops():
    stages = zzz_catalog()['stages']
    materials, discs, items, sets = {}, [], {}, {}
    for stage in stages:
        if stage['category']=='驱动盘':
            discs.append({'mission_type_name':stage['name'],'mission_type_name_display':stage['drops']})
            for drop in stage['drop_sets']:
                sets[drop['id']]={'zh':{'name':drop['name']}}
        else:
            category = '代理人技能' if stage['category']=='技能材料' else stage['category']
            mission = {'mission_name':stage['name']}
            for drop in stage['drop_items']:
                items[drop['id']]={'name':drop['name']}
                if category=='代理人晋升':
                    mission['mission_name_display']=drop['name'].removeprefix('高阶').removesuffix('认证章')
                if category=='音擎改装':
                    mission['mission_name_display']=drop['name'].removeprefix('特化型').removesuffix('组件')
            materials.setdefault(category,[]).append(mission)
    raw = yaml.safe_dump([{'tab_name':'训练','category_list':[
        {'category_name':'实战模拟室','mission_type_list':[{'mission_type_name':k,'mission_list':v} for k,v in materials.items()]},
        {'category_name':'区域巡防','mission_type_list':discs}]}],allow_unicode=True).encode()
    generated = IMPORTER['build_zzz'](raw,sets,items)['stages']
    assert generated == [{**{k:v for k,v in s.items() if k not in ('icons','navigation_verified')},
                          'navigation_supported':s['navigation_verified']} for s in stages]
    assert len([s for s in generated if s['category']=='驱动盘'])==16
    assert [s['value'] for s in generated if s['navigation_supported']]==['zzz:skill:heating-test']
    sets[next(iter(sets))]['zh']['name']='unverified'
    with pytest.raises(ValueError,match='identity'):
        IMPORTER['build_zzz'](raw,sets,items)


def test_importer_encodes_real_asset_names_and_rejects_nonasset_paths():
    image = IMPORTER['icon']('zzz',{'icon':'UI/Sprite/SuitBranch&BladeSong.png'},'折枝剑歌')
    assert image['url'].endswith('SuitBranch%26BladeSong.webp')
    with pytest.raises(ValueError,match='Unexpected'):
        IMPORTER['icon']('starrail',{'icon':'https://invalid.example/icon.png'},'invalid')


def test_changed_pinned_download_never_overwrites_snapshots(tmp_path, monkeypatch):
    main = IMPORTER['main']
    old = {'downloads':[{'url':next(iter(IMPORTER['URLS'].values())),'sha256':hashlib.sha256(b'old').hexdigest()}]}
    manifest = tmp_path/'stage-icon-sources.json'
    manifest.write_text(json.dumps(old),encoding='utf-8')
    before = manifest.read_bytes()
    monkeypatch.setitem(main.__globals__,'OUT',tmp_path)
    monkeypatch.setattr('sys.argv',['import-zzz-stages-and-icons.py','--checkout',str(tmp_path/'checkout')])
    monkeypatch.setattr(main.__globals__['subprocess'],'check_output',lambda *_:b'fixture')
    client=Mock()
    client.get.return_value=SimpleNamespace(content=b'changed',raise_for_status=lambda:None)
    context=Mock()
    context.__enter__=Mock(return_value=client)
    context.__exit__=Mock(return_value=False)
    monkeypatch.setattr(main.__globals__['httpx'],'Client',lambda **_:context)
    with pytest.raises(ValueError,match='Pinned source changed'):
        main()
    assert manifest.read_bytes()==before
    assert list(tmp_path.iterdir())==[manifest]


@pytest.mark.parametrize('category',['基础材料','代理人晋升','音擎改装','技能材料','驱动盘'])
@pytest.mark.parametrize('navigation_only',[False,True])
def test_regular_targets_use_shared_worker_without_changing_saved_settings(tmp_path,category,navigation_only,monkeypatch):
    stage=next(s for s in zzz_catalog()['stages'] if s['category']==category and not s['navigation_verified'])
    exe=tmp_path/'fixture.exe'
    exe.write_bytes(b'isolated fixture')
    store=Store(tmp_path/'data')
    config=NativeConfig(game='zzz',game_path=str(exe),window_title='Fixture',tasks=['power'],
                        stage=stage['value'],zzz_hold_attack_confirmed=True,filter_equipment=False)
    with TestClient(create_app(store.directory,start_worker=False)) as client:
        assert client.put('/api/native/zzz',json=config.model_dump()).status_code==200
        saved=client.get('/api/native/zzz').json()
        assert saved['config']['stage']==stage['value']
        assert 'icon' not in json.dumps(saved['config'])
    before=store.setting('native_zzz')
    profile=NativeCatalog(store,'zzz').save(config)
    Hub(store).submit(profile['id'],'catalog-guard',['power'],navigation_only=navigation_only)
    run=store.claim()
    session=SimpleNamespace(check=Mock(),focus=Mock(),close=Mock())
    factory=Mock(return_value=session)
    engine=SimpleNamespace(execute=Mock(return_value='fixture power'),navigate_power=Mock(return_value='fixture navigation'))
    monkeypatch.setattr('game_hub.native.adapter.desktop_ready',lambda:(True,''))
    status,_=NativeAdapter(store,factory,lambda *_:engine).execute(run,lambda:False)
    assert status=='succeeded'
    factory.assert_called_once()
    (engine.navigate_power if navigation_only else engine.execute).assert_called_once()
    session.close.assert_called_once()
    assert store.setting('native_zzz')==before


def test_regular_navigation_no_longer_uses_live_evidence_as_a_whitelist():
    for stage in zzz_catalog()['stages']:
        navigation_preflight(stage['value'])
        assert stage['navigation_supported'] is True
        assert stage['navigation_verified']==(stage['value']=='zzz:skill:heating-test')
    assert icon_catalog()['delivery']=='remote-references'



def guide(stages, discs):
    """A pinned-guide stand-in built from the shipped catalog, with the given 区域巡防 entries."""
    materials, items, sets = {}, {}, {}
    for stage in stages:
        if stage['category']=='驱动盘':
            for drop in stage['drop_sets']:
                sets[drop['id']]={'zh':{'name':drop['name']}}
            continue
        category = '代理人技能' if stage['category']=='技能材料' else stage['category']
        mission = {'mission_name':stage['name']}
        for drop in stage['drop_items']:
            items[drop['id']]={'name':drop['name']}
            if category=='代理人晋升':
                mission['mission_name_display']=drop['name'].removeprefix('高阶').removesuffix('认证章')
            if category=='音擎改装':
                mission['mission_name_display']=drop['name'].removeprefix('特化型').removesuffix('组件')
        materials.setdefault(category,[]).append(mission)
    raw = yaml.safe_dump([{'tab_name':'训练','category_list':[
        {'category_name':'实战模拟室','mission_type_list':[{'mission_type_name':k,'mission_list':v} for k,v in materials.items()]},
        {'category_name':'区域巡防','mission_type_list':discs}]}],allow_unicode=True).encode()
    return raw, sets, items


def test_a_supplemented_stage_is_added_once_and_keeps_the_id_a_later_guide_would_give_it():
    stages = zzz_catalog()['stages']
    added = next(s for s in stages if s['name']=='扈从与私兵')
    assert [d['name'] for d in added['drop_sets']] == ['星之碑','赤翼夜曲']
    assert added['value'] == 'zzz:disc:f5acbcc0cc82e2e2' and not added['navigation_verified']
    listed = [{'mission_type_name':s['name'],'mission_type_name_display':s['drops']}
              for s in stages if s['category']=='驱动盘' and s['name']!='扈从与私兵']
    without = IMPORTER['build_zzz'](*guide(stages, listed))
    listing = IMPORTER['build_zzz'](*guide(stages, listed+[{'mission_type_name':'扈从与私兵',
                                                             'mission_type_name_display':'星之碑 赤翼夜曲'}]))
    assert [s['value'] for s in without['stages']] == [s['value'] for s in listing['stages']] == [s['value'] for s in stages]
    assert without['supplements'][0]['value'] == added['value'] and not without['supplements'][0]['live_verified']
    assert listing['supplements'] == []        # the guide lists it now: no longer a supplement, same ID
