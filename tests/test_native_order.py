import json
from types import SimpleNamespace

import pytest

from game_hub.native.adapter import NativeAdapter
from game_hub.native.config import NativeCatalog, NativeConfig
from game_hub.native.session import Attention
from game_hub.service import Hub
from game_hub.store import Store
from game_hub.worker import execute_one


@pytest.mark.parametrize('game,selected,expected',[
    ('starrail',['pass','daily','power','email','assignments'],['power','assignments','email','daily','pass']),
    ('zzz',['pass','email','coffee','daily','shop','signin'],['signin','coffee','shop','email','daily','pass']),
])
def test_old_profiles_and_queued_runs_execute_dailies_before_rewards(tmp_path,monkeypatch,game,selected,expected):
    store=Store(tmp_path/'data');exe=tmp_path/'Fixture.exe';exe.write_bytes(b'isolated')
    config=NativeConfig(game=game,game_path=str(exe),window_title='Fixture',tasks=selected,
                        stage='Fixture',rounds=1,filter_equipment=False,auto_battle_confirmed=True,
                        coffee='Fixture',allow_coffee_purchase=True,rules=[{'name':'保留规则','required':['暴击率']}])
    profile=NativeCatalog(store,game).save(config)
    legacy=[{'id':k,'name':k,'label':k} for k in selected]
    with store.connect() as db:db.execute('UPDATE profiles SET tasks=? WHERE id=?',(json.dumps(legacy),profile['id']))
    saved_before=store.profile(profile['id'])
    result=Hub(store).submit(profile['id'],'order')
    assert [i['id'] for i in result['run']['items']]==expected
    assert store.profile(profile['id'])==saved_before
    assert NativeCatalog(store,game).config().model_dump()==config.model_dump()
    claimed=store.claim()
    # Simulate a batch already queued in the old sequence. Worker must normalize.
    claimed['items']=list(reversed(claimed['items']))
    claimed['snapshot']['config'].pop('discard_unconfigured_sets')
    executed=[]
    session=SimpleNamespace(focus=lambda:None,check=lambda:None,close=lambda:None,evidence=lambda:None)
    engine=SimpleNamespace(execute=lambda task:executed.append(task) or '已确认')
    monkeypatch.setattr('game_hub.native.adapter.desktop_ready',lambda:(True,''))
    # This test isolates ordering, not real-screen readiness. Its fake engine
    # cannot consume power and deliberately uses a non-game stage name.
    monkeypatch.setattr('game_hub.native.calibration.battle_preflight',lambda _:None)
    execute_one(store,NativeAdapter(store,lambda *_:session,lambda *_:engine),claimed,lambda:False)
    assert executed==expected and store.run(claimed['id'])['status']=='succeeded'


def test_failed_daily_still_finishes_remaining_items_of_the_same_game(tmp_path,monkeypatch):
    store=Store(tmp_path/'data');exe=tmp_path/'Fixture.exe';exe.write_bytes(b'isolated')
    config=NativeConfig(game='zzz',game_path=str(exe),window_title='Fixture',tasks=['daily','pass','shop'])
    profile=NativeCatalog(store,'zzz').save(config)
    Hub(store).submit(profile['id'],'order-failure');claimed=store.claim()
    executed=[]
    def execute(task):
        executed.append(task)
        if task=='shop':raise Attention('经营尚未确认完成')
        return '已确认'
    session=SimpleNamespace(focus=lambda:None,check=lambda:None,close=lambda:None,evidence=lambda *_:None)
    monkeypatch.setattr('game_hub.native.adapter.desktop_ready',lambda:(True,''))
    execute_one(store,NativeAdapter(store,lambda *_:session,lambda *_:SimpleNamespace(execute=execute)),claimed,lambda:False)
    assert executed==['shop','daily','pass']
    result=store.run(claimed['id'])
    assert result['status']=='needs_attention' and '经营尚未确认完成' in result['message']
    assert {i['id']:i['status'] for i in result['items']}=={'shop':'needs_attention','daily':'succeeded','pass':'succeeded'}


def test_failures_in_a_row_are_skipped_and_the_rest_still_runs(tmp_path,monkeypatch):
    # User 2026-12-05: a stuck item is skipped; two in a row no longer end the game's list.
    store=Store(tmp_path/'data');exe=tmp_path/'Fixture.exe';exe.write_bytes(b'isolated')
    config=NativeConfig(game='zzz',game_path=str(exe),window_title='Fixture',tasks=['daily','pass','shop'])
    profile=NativeCatalog(store,'zzz').save(config)
    Hub(store).submit(profile['id'],'order-two');claimed=store.claim()
    executed=[]
    def execute(task):
        executed.append(task)
        raise Attention('游戏未进入可操作画面')
    session=SimpleNamespace(focus=lambda:None,check=lambda:None,close=lambda:None,evidence=lambda *_:None)
    monkeypatch.setattr('game_hub.native.adapter.desktop_ready',lambda:(True,''))
    execute_one(store,NativeAdapter(store,lambda *_:session,lambda *_:SimpleNamespace(execute=execute)),claimed,lambda:False)
    assert executed==['shop','daily','pass']
    result=store.run(claimed['id'])
    assert result['status']=='needs_attention'
    assert {i['status'] for i in result['items']}=={'needs_attention'}
