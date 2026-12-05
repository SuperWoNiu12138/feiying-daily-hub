from types import SimpleNamespace
import json
from pathlib import Path
import runpy

import pytest
from fastapi.testclient import TestClient

from game_hub.app import create_app
from game_hub.native.config import NativeConfig
from game_hub.native.session import Attention, Word
from game_hub.native.stages import confirmed_challenge, identify_stage, stage_catalog, stage_target, visible_stage
from game_hub.native.ui import UI
from game_hub.native.engine import Engine
from game_hub.store import Store


def screen(*texts):
    return [Word(t,(100,100+i*45,300,40),.99) for i,t in enumerate(texts)]+[Word('挑战',(1500,900,200,70),.99)]


def test_stage_catalog_has_categories_rewards_and_distinct_regions():
    catalog=stage_catalog()
    assert len(catalog['stages']) >= 80
    assert len({s['value'] for s in catalog['stages']}) == len(catalog['stages'])
    assert {s['category'] for s in catalog['stages']} == {'侵蚀隧洞','饰品提取','拟造花萼（金）','拟造花萼（赤）','凝滞虚影'}
    stage=next(s for s in catalog['stages'] if '快枪手' in s['drops'])
    assert stage_target(stage['value']) == stage
    assert stage_target('旧配置关卡')['name']=='旧配置关卡'
    latest=next(s for s in catalog['stages'] if s['name']=='密伶之径')
    assert latest['region']=='生研院' and latest['power']==40
    assert {'戏梦点星的伶人','贪噬禁果的异端'} <= set(latest['drops'].split())
    with pytest.raises(Attention):stage_target('sr:unknown')


@pytest.mark.parametrize('upstream_name', ['幽冥之径', '药使之径'])
def test_live_cavern_name_correction_preserves_id_and_unblocks_unique_titles(tmp_path, monkeypatch, upstream_name):
    corrected = stage_target('sr:b6bbc43206968948')
    assert (corrected['name'], corrected['region']) == ('药使之径', '丹鼎司')
    original = stage_target('sr:da488b873086ae4f')
    assert visible_stage(screen('幽冥之径·侵蚀隧洞'), original)
    assert not visible_stage(screen('幽冥之径·侵蚀隧洞'), corrected)
    root = Path(__file__).resolve().parents[1]
    supplements = root / 'assets/native/catalog/starrail-stage-supplements.json'
    destination = tmp_path / 'assets/native/catalog'
    destination.mkdir(parents=True)
    (destination / supplements.name).write_bytes(supplements.read_bytes())
    script = runpy.run_path(str(root / 'scripts/import-stage-catalog.py'))
    main = script['main']
    monkeypatch.setitem(main.__globals__, 'ROOT', tmp_path)
    monkeypatch.setattr('sys.argv', ['import-stage-catalog.py', '--checkout', str(tmp_path / 'checkout')])
    raw = ('- tab_name: 生存索引\n  category_list:\n  - category_name: 侵蚀隧洞\n'
           f'    mission_list:\n    - mission_name: {upstream_name}\n      region_name: 丹鼎司\n'
           '      power: 40\n').encode('utf-8')
    monkeypatch.setattr(main.__globals__['subprocess'], 'check_output',
                        lambda args, **kwargs: '0' * 40 if 'rev-parse' in args else raw)
    main()
    generated = json.loads((destination / 'starrail-stages.json').read_text(encoding='utf-8'))['stages']
    assert len(generated) == 2
    assert next(s for s in generated if s['region'] == '丹鼎司') == {k:v for k,v in corrected.items() if k!='icons'}


def test_stage_recognition_requires_challenge_page_and_unique_region():
    catalog=stage_catalog()['stages']
    stage=next(s for s in catalog if '快枪手' in s['drops'])
    assert identify_stage(screen(stage['name']))['value']==stage['value']
    with pytest.raises(Attention,match='列表'):
        identify_stage(screen('生存索引',stage['name']))
    with pytest.raises(Attention,match='挑战页'):
        identify_stage([Word(stage['name'],(100,100,300,40),.99)])
    repeated=[s for s in catalog if s['name']=='回忆之蕾']
    with pytest.raises(Attention,match='同名'):
        identify_stage(screen('回忆之蕾'))
    assert identify_stage(screen('回忆之蕾',repeated[0]['region']))['value']==repeated[0]['value']
    assert not visible_stage(screen('回忆之蕾'), repeated[0])


def test_challenge_title_refinement_does_not_guess_duplicate_region():
    target = next(s for s in stage_catalog()['stages'] if s['name'] == '回忆之蕾')
    crops = []
    def recognize(rect):
        crops.append(rect)
        return [Word('回忆之蕾·拟造花萼（金）', (1200,110,400,40), .99)]
    ui = UI(SimpleNamespace(ocr_region=recognize), 'starrail', lambda _: None)
    ui.words = screen('回忆之蕾')
    assert not confirmed_challenge(ui, target)
    assert crops == [(1200,110,1880,165)]
    ui.words.append(Word(target['region'], (1200,180,300,40), .99))
    assert confirmed_challenge(ui, target)


def test_unknown_stage_can_be_read_without_guessing_drops_or_ambiguous_titles():
    stage=identify_stage(screen('侵蚀隧洞·测试之径'))
    assert stage['value']=='测试之径' and '未推断掉落' in stage['drops']
    with pytest.raises(Attention):identify_stage(screen('测试之径','另个之径'))
    words=screen('测试之径');words[0]=Word('测试之径',(100,100,300,40),.8)
    with pytest.raises(Attention):identify_stage(words)


def test_read_stage_accepts_incomplete_form_and_never_saves_or_runs(tmp_path,monkeypatch):
    store=Store(tmp_path/'data')
    stage=next(s for s in stage_catalog()['stages'] if '快枪手' in s['drops'])
    closed=[]
    def factory(config,directory,stopping,readonly):
        assert readonly and config.tasks==[] and not config.stage and not config.rules
        return SimpleNamespace(read=lambda:screen(stage['name']),evidence=lambda _:None,close=lambda:closed.append(True))
    monkeypatch.setattr('game_hub.native.session.Session',factory)
    with TestClient(create_app(store.directory,start_worker=False)) as client:
        result=client.post('/api/native/starrail/stage/inspect',json={'game_path':'Fixture.exe','window_title':'Fixture'})
        assert result.status_code==200 and result.json()['stage']['value']==stage['value']
        assert client.post('/api/native/zzz/stage/inspect',json={'game_path':'Fixture.exe'}).status_code==400
        assert store.profiles()==[] and store.runs()==[] and store.setting('native_starrail') is None
    assert closed==[True]


def test_catalog_stage_roundtrip_keeps_user_choice_and_battle_preflight(tmp_path):
    exe=tmp_path/'Fixture.exe';exe.write_bytes(b'isolated')
    stage=stage_catalog()['stages'][0]
    config=NativeConfig(game='starrail',game_path=str(exe),window_title='Fixture',tasks=['power'],
                        stage=stage['value'],auto_battle_confirmed=True,rules=[{'name':'暴击','required':['暴击率']}])
    with TestClient(create_app(tmp_path/'data',start_worker=False)) as client:
        assert client.put('/api/native/starrail',json=config.model_dump()).status_code==200
        assert client.get('/api/native/starrail').json()['config']['stage']==stage['value']
        assert client.get('/api/runs').json()==[]
    class NoInputs:
        def read(self):pytest.fail('Battle preflight must stop before reading or inputs')
    with pytest.raises(Attention,match='未消耗体力'):
        Engine(NoInputs(),config,lambda _:None).power()
