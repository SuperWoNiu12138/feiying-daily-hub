import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from game_hub.app import create_app
from game_hub.native.adapter import NativeAdapter
from game_hub.native.config import NativeCatalog, NativeConfig
from game_hub.service import Hub
from game_hub.store import Conflict, Store
from game_hub.native.session import Attention, Word
from game_hub.native.ui import UI
from game_hub.native.zzz_material import HOLD_SECONDS, MAX_ATTACK_HOLDS, MaterialPort
from game_hub.native.zzz_trial import claim_trial, load_trial
import json


def fixture(tmp_path, game='zzz'):
    exe=tmp_path/'fixture.exe'
    exe.write_bytes(b'fixture')
    store=Store(tmp_path/'data')
    config=NativeConfig(game=game,game_path=str(exe),window_title='Fixture',tasks=['power'],
                        stage='zzz:skill:heating-test' if game=='zzz' else 'sr:a1a6cc12ebdddce7',
                        zzz_hold_attack_confirmed=True,auto_battle_confirmed=True,filter_equipment=False)
    return store,NativeCatalog(store,game).save(config)


@pytest.mark.parametrize('mode',['team','single'])
def test_material_probe_scope_snapshot_dispatch_and_preservation(tmp_path,monkeypatch,mode):
    store,profile=fixture(tmp_path)
    before=store.setting('native_zzz')
    result=Hub(store).submit(profile['id'],'same',['power'],zzz_material_check=mode)
    assert Hub(store).submit(profile['id'],'same',['power'],zzz_material_check=mode)['deduplicated']
    with pytest.raises(Conflict):
        Hub(store).submit(profile['id'],'same',['power'],zzz_material_check='single' if mode=='team' else 'team')
    with pytest.raises(Conflict):
        Hub(store).submit(profile['id'],'different',['power'])
    run=store.claim()
    assert run['id']==result['run']['id']
    check=Mock(return_value='Scoped check only')
    engine=SimpleNamespace(check_zzz_material=check,execute=Mock(side_effect=AssertionError('no normal daily')))
    session=SimpleNamespace(focus=Mock(),check=Mock(),close=Mock())
    monkeypatch.setattr('game_hub.native.adapter.desktop_ready',lambda:(True,''))
    assert NativeAdapter(store,lambda *_:session,lambda *_:engine).execute(run,lambda:False)==('succeeded','Scoped check only')
    check.assert_called_once_with(mode)
    session.close.assert_called_once()
    assert store.setting('native_zzz')==before


@pytest.mark.parametrize('changes',[{'navigation_only':True},{'battle_check':True},{'settlement_inspect':True},
                                   {'settlement_apply':True},{'navigation_origin':'world'},
                                   {'task_ids':['coffee']},{'zzz_material_check':'unrestricted'}])
def test_material_probe_rejects_unsafe_combinations(tmp_path,changes):
    store,profile=fixture(tmp_path)
    params={'task_ids':['power'],'zzz_material_check':'team',**changes}
    with pytest.raises(ValueError):
        Hub(store).submit(profile['id'],**params)
    assert not store.runs()


def test_material_probe_rejects_other_game_and_unknown_api_mode(tmp_path):
    store,profile=fixture(tmp_path,'starrail')
    with pytest.raises(ValueError):
        Hub(store).submit(profile['id'],task_ids=['power'],zzz_material_check='team')
    with TestClient(create_app(store.directory,start_worker=False)) as client:
        assert client.post('/api/runs',json={'profile_id':profile['id'],'task_ids':['power'],'zzz_material_check':'unsafe'}).status_code==422
    assert not store.runs()


def port_fixture(tmp_path,words):
    session=SimpleNamespace(directory=tmp_path,read=Mock(return_value=words),image=None,
                            evidence=Mock(),click=Mock(),key=Mock(),sleep=Mock(),release_left=Mock(),
                            press_left=Mock(),white_symbol=Mock(return_value=[]),ocr_region=Mock(return_value=[]),
                            template=Mock(return_value=[]))
    ui=UI(session,'zzz',Mock())
    ui.words=[Word('下一步',(1698,1014,76,30),.99)]
    config=NativeConfig(game='zzz',tasks=['power'],stage='zzz:skill:heating-test',
                        zzz_hold_attack_confirmed=True,filter_equipment=False)
    return MaterialPort(ui,config),session


def team_words():
    return [Word('战斗设置',(164,1012,108,34),.99),Word('预备编队',(414,1012,106,36),.99),
            Word('出战',(1704,1014,56,32),.99),Word('蕾米埃尔',(242,895,118,36),.98),
            Word('240/60',(1500,1014,94,30),.99)]


def test_team_needs_current_page_and_first_slot_remiel(tmp_path,monkeypatch):
    port,session=port_fixture(tmp_path,team_words())
    monkeypatch.setattr(port,'read_battery',lambda:SimpleNamespace(available=240,cost=60))
    port.start()
    assert session.click.call_count==2
    assert session.click.call_args.args[0].text=='出战'
    assert port.current['state']=='starting'


@pytest.mark.parametrize('replacement',[Word('蕾米埃尔',(718,897,118,36),.99),
                                       Word('蕾米埃尔',(242,895,118,36),.6),
                                       Word('另一角色',(242,895,118,36),.99)])
def test_wrong_or_uncertain_first_slot_never_deploys(tmp_path,monkeypatch,replacement):
    words=[w for w in team_words() if w.text!='蕾米埃尔']+[replacement]
    port,session=port_fixture(tmp_path,words)
    monkeypatch.setattr(port,'read_battery',lambda:SimpleNamespace(available=240,cost=60))
    with pytest.raises(Attention,match='1号位'):
        port.start()
    assert session.click.call_count==1
    assert session.click.call_args.args[0].text=='下一步'


def test_attack_waits_for_real_battle_screen_then_holds_after_one_second(tmp_path,monkeypatch):
    port,session=port_fixture(tmp_path,[])
    port.current={'attacks':0,'restarts':0,'state':'starting'}
    shown=iter([[],[],[Word('zzz_battle_pause',(75,50,50,50),.9)],[Word('zzz_battle_pause',(75,50,50,50),.9)]])
    session.template=Mock(side_effect=lambda *a,**k:next(shown))
    port.wait_battle_ready()
    assert port.current['state']=='hud_ready'
    assert session.template.call_count==4
    assert all(call.args[0]=='zzz_battle_pause' and call.kwargs['threshold']==.75 for call in session.template.call_args_list)
    session.press_left.assert_not_called()


def test_no_battle_screen_never_presses(tmp_path,monkeypatch):
    port,session=port_fixture(tmp_path,[])
    port.current={'attacks':0,'restarts':0,'state':'starting'}
    clock=[1000.0]
    monkeypatch.setattr('game_hub.native.zzz_material.time.monotonic',lambda:clock[0])
    session.sleep=lambda seconds:clock.__setitem__(0,clock[0]+seconds)
    with pytest.raises(Attention,match='未确认进入战斗画面'):
        port.wait_battle_ready()
    with pytest.raises(Attention,match='战斗画面消失'):
        port.assert_battle()
    session.press_left.assert_not_called()


def test_hold_count_is_bounded(tmp_path):
    port,session=port_fixture(tmp_path,[])
    port.current={'attacks':MAX_ATTACK_HOLDS,'restarts':0}
    with pytest.raises(Attention,match='上限'):
        port.press_attack()
    session.press_left.assert_not_called()


def test_failed_result_page_releases_attack_and_stops_but_success_title_alone_does_not(tmp_path,monkeypatch):
    title=[Word('挑战结果',(780,180,400,90),.99)]
    success=title+[Word('完成',(1700,1010,70,35),.99),Word('再来一次',(1320,1010,120,35),.99)]
    clock=[1000.0]
    monkeypatch.setattr('game_hub.native.zzz_material.time.monotonic',lambda:clock[0])
    # Title first, buttons a moment later: a success, not a failure.
    port,session=port_fixture(tmp_path,title)
    frames=iter([title,title,success])
    def read():
        clock[0]+=2
        return next(frames)
    session.read=read
    port.wait_settlement()
    session.release_left.assert_called_once()
    # Title that never gets its buttons: failure, attack released, nothing clicked.
    clock[0]=1000.0
    port,session=port_fixture(tmp_path,title)
    def stuck():
        clock[0]+=2
        return title
    session.read=stuck
    with pytest.raises(Attention,match='未取得成功结算'):
        port.wait_settlement()
    session.release_left.assert_called()
    session.click.assert_not_called()


def test_attack_is_released_and_pressed_again_while_battle_continues(tmp_path,monkeypatch):
    port,session=port_fixture(tmp_path,[])
    port.current={'attacks':1,'restarts':0}
    port.hold_started=time.monotonic()-HOLD_SECONDS-1
    frames=iter([[],[Word('完成',(1700,1010,70,35),.99),Word('再来一次',(1320,1010,120,35),.99)]])
    session.read=lambda:next(frames)
    port.wait_settlement()
    session.release_left.assert_called()


def test_result_needs_unique_two_buttons_and_releases_before_return(tmp_path):
    words=[Word('完成',(1700,1010,70,35),.99),Word('再来一次',(1320,1010,120,35),.99)]
    port,session=port_fixture(tmp_path,words)
    port.wait_settlement()
    session.release_left.assert_called_once()
    session.click.assert_not_called()
    port.u.words=words+[words[0]]
    assert not port.settlement()


def test_food_popup_only_confirms_exact_reward_never_goes_to_source(tmp_path):
    words=[Word('获得',(930,409,56,28),.99),Word('食物',(943,619,34,20),.99),
           Word('确认',(1100,720,60,30),.99),Word('前往',(800,720,55,30),.99)]
    port,session=port_fixture(tmp_path,words)
    port.u.read()
    assert not port.returned()
    assert session.click.call_args.args[0].text=='确认'
    words[0]=Word('购买',(930,409,56,28),.99)
    session.read.return_value=words
    session.click.reset_mock()
    port.u.read()
    assert not port.returned()
    session.click.assert_not_called()


def test_continuation_budget_requires_bound_settlement_and_is_one_use(tmp_path):
    store,profile=fixture(tmp_path)
    first=Hub(store).submit(profile['id'],task_ids=['power'],zzz_material_check='single')['run']
    store.claim()
    store.finish(first['id'],'needs_attention','Return popup')
    folder=store.directory/'native-runs'/first['id']
    folder.mkdir(parents=True)
    path=folder/'zzz-material-result.json'
    proof={'stage':'zzz:skill:heating-test','initial_available':240,
           'battles':[{'before':240,'cost':60,'state':'settlement'}]}
    path.write_text(json.dumps(proof),encoding='utf-8')
    config=store.run(first['id'],internal=True)['snapshot']['config']
    trial=load_trial(store,first['id'],profile['id'],config)
    claimed=claim_trial(trial,'new-run')
    assert claimed['initial_available']//60-1==3 and claimed['source_run']==first['id']
    with pytest.raises(ValueError,match='已经领取'):
        load_trial(store,first['id'],profile['id'],config)
    with pytest.raises(Attention,match='其他任务领取'):
        claim_trial(trial,'duplicate-run')


@pytest.mark.parametrize('params',[{'zzz_material_check':'remaining'},
                                   {'zzz_material_check':'single','zzz_trial_id':'a'*32},
                                   {'zzz_trial_id':'a'*32},
                                   {'zzz_material_check':'remaining','zzz_trial_id':'..\\other'}])
def test_invalid_trial_reference_never_queues(tmp_path,params):
    store,profile=fixture(tmp_path)
    with pytest.raises(ValueError,match='校准编号'):
        Hub(store).submit(profile['id'],task_ids=['power'],**params)
    assert not store.runs()
