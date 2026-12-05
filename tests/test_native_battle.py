from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from game_hub.native.battle import AutoBattle, auto_state
from game_hub.native.session import ASSETS, Attention
from game_hub.native.config import NativeCatalog, NativeConfig
from game_hub.native.adapter import NativeAdapter
from game_hub.service import Hub
from game_hub.store import Conflict, Store


def battle_frame(state):
    image=np.zeros((1080,1920,3),dtype=np.uint8)
    image[26:70,1724:1804]=cv2.imread(str(ASSETS/'image'/f'sr_battle_auto_{state}.png'))
    image[30:65,1846:1878]=cv2.imread(str(ASSETS/'image/sr_battle_pause_marker.png'))
    return image


def test_actual_off_on_crops_require_independent_battle_marker():
    off,on=battle_frame('off'),battle_frame('on')
    assert auto_state(off) is False
    assert auto_state(on) is True
    for image in [off,on]:
        image[30:65,1846:1878]=0
        assert auto_state(image) is None
    mixed=battle_frame('on')
    mixed[26:70,1724:1804]=((battle_frame('on')[26:70,1724:1804].astype(int)+
                            battle_frame('off')[26:70,1724:1804].astype(int))//2).astype(np.uint8)
    assert auto_state(mixed) is None
    assert auto_state(np.zeros((720,1280,3),dtype=np.uint8)) is None


def test_auto_enable_is_idempotent_and_unknown_never_toggles():
    session=SimpleNamespace(image=battle_frame('off'),read=lambda:[],sleep=lambda _:None,evidence=Mock())
    session.click=Mock(side_effect=lambda _:setattr(session,'image',battle_frame('on')))
    port=AutoBattle(session)
    assert '已开启' in port.ensure()
    assert session.click.call_count==1
    assert '未重复' in port.ensure()
    assert session.click.call_count==1
    session.image[:]=0
    with pytest.raises(Attention,match='未可靠识别'):port.ensure()
    assert session.click.call_count==1


def test_auto_after_click_unknown_stops_without_repeated_toggle():
    session=SimpleNamespace(image=battle_frame('off'),read=lambda:[],sleep=lambda _:None,evidence=Mock())
    session.click=Mock(side_effect=lambda _:setattr(session,'image',np.zeros((1080,1920,3),dtype=np.uint8)))
    with pytest.raises(Attention,match='已点击一次'):AutoBattle(session).ensure()
    assert session.click.call_count==1


def test_auto_waits_for_stable_state_across_transition_frames():
    frames=[np.zeros((1080,1920,3),dtype=np.uint8),battle_frame('on'),battle_frame('on')]
    session=SimpleNamespace(image=frames[0],read=lambda:setattr(session,'image',frames.pop(0)) if frames else [],
                            sleep=lambda _:None,evidence=Mock())
    session.click=Mock()
    assert '未重复切换' in AutoBattle(session).ensure()
    assert session.click.call_count==0


@pytest.fixture
def saved(tmp_path):
    store=Store(tmp_path/'data')
    exe=tmp_path/'Fixture.exe';exe.write_bytes(b'fixture')
    config=NativeConfig(game='starrail',game_path=str(exe),window_title='Fixture',tasks=['power'],
                        stage='Fixture',auto_battle_confirmed=True,filter_equipment=False)
    profile=NativeCatalog(store,'starrail').save(config)
    return store,config,profile


def test_existing_battle_mode_scope_and_request_dedup(saved):
    store,config,profile=saved
    hub=Hub(store)
    for mode in ['navigation_only','settlement_inspect','settlement_apply']:
        with pytest.raises(ValueError):hub.submit(profile['id'],task_ids=['power'],battle_check=True,**{mode:True})
    with pytest.raises(ValueError):hub.submit(profile['id'],battle_check=True)
    result=hub.submit(profile['id'],'same',['power'],battle_check=True)
    assert hub.submit(profile['id'],'same',['power'],battle_check=True)['deduplicated']
    with pytest.raises(Conflict):hub.submit(profile['id'],'same',['power'])
    with pytest.raises(Conflict):hub.submit(profile['id'],'other',['power'])
    assert store.setting('native_starrail')==config.model_dump()
    run=store.run(result['run']['id'],internal=True)
    assert run['snapshot']['battle_check'] is True
    assert '不再开本' in run['profile_name']


def test_existing_battle_mode_uses_same_worker_and_never_new_challenge(saved,monkeypatch):
    store,config,profile=saved
    Hub(store).submit(profile['id'],task_ids=['power'],battle_check=True)
    run=store.claim()
    monkeypatch.setattr('game_hub.native.adapter.desktop_ready',lambda:(True,''))
    session=SimpleNamespace(focus=Mock(),check=Mock(),close=Mock())
    engine=SimpleNamespace(finish_current_battle=Mock(return_value='当前战斗已结算；未开始下一场'),
                           execute=Mock(side_effect=AssertionError('must not start power')))
    adapter=NativeAdapter(store,session_factory=lambda *a:session,engine_factory=lambda *a:engine)
    status,message=adapter.execute(run,lambda:False)
    assert status=='succeeded' and '未开始下一场' in message
    engine.finish_current_battle.assert_called_once()
    engine.execute.assert_not_called()
    session.close.assert_called_once()


def test_automatic_capture_fallback_is_logged_quietly(saved,monkeypatch):
    store,config,profile=saved
    Hub(store).submit(profile['id'],task_ids=['power'],battle_check=True)
    run=store.claim()
    monkeypatch.setattr('game_hub.native.adapter.desktop_ready',lambda:(True,''))
    session=SimpleNamespace(focus=Mock(),check=Mock(),close=Mock(),capture_method='PrintWindow')
    engine=SimpleNamespace(finish_current_battle=Mock(return_value='当前战斗已结算；未开始下一场'))
    NativeAdapter(store,session_factory=lambda *a:session,engine_factory=lambda *a:engine).execute(run,lambda:False)
    events=[e for e in store.events(run['id'],0) if 'PrintWindow' in e['message']]
    assert len(events)==1 and events[0]['level']=='info'


def test_regular_farming_does_not_require_per_stage_live_evidence(monkeypatch):
    from game_hub.native import calibration
    from game_hub.native.stages import stage_catalog
    stages=[x for x in stage_catalog()['stages'] if x['category']=='侵蚀隧洞']
    record={'settlement':True,'batch':True,'categories':['侵蚀隧洞'],'stages':[stages[0]['value']]}
    monkeypatch.setattr(calibration,'validation_record',lambda:record)
    assert calibration.battle_preflight(NativeConfig(game='starrail',stage=stages[0]['value'])) is None
    assert calibration.battle_preflight(NativeConfig(game='starrail',stage=stages[1]['value'])) is None
    assert calibration.validation_record()==record


def test_team_confirmation_retries_only_while_same_page_is_visible(monkeypatch):
    from game_hub.native.batch import WindowsBatchPort
    from game_hub.native.session import Word
    from game_hub.native.power import PowerState
    state=['challenge'];clicks=[]
    challenge=[Word('挑战',(1600,966,100,34))]
    team=[Word('队伍',(94,41,56,26)),Word('快速编队',(1266,968,102,32)),Word('开始挑战',(1622,966,106,34))]
    def click(word):
        clicks.append(word.text)
        if word.text=='挑战':state[0]='team'
        # Model an entrance-animation click that was not accepted. A second
        # confirmation is allowed only after fresh independent team anchors.
        elif clicks.count('开始挑战')==2:state[0]='battle'
    session=SimpleNamespace(read=lambda:challenge if state[0]=='challenge' else team if state[0]=='team' else [],
                            click=click,sleep=lambda _:None,evidence=Mock())
    config=NativeConfig(game='starrail',stage='sr:a1a6cc12ebdddce7',auto_battle_confirmed=True)
    port=WindowsBatchPort(session,config)
    port.disable_quick_refill=Mock()
    def read():
        port.u.read()
        return PowerState(config.stage,160,40,4,6)
    port.read=read
    port.battle_visible=lambda:state[0]=='battle'
    ensure=Mock(return_value='自动战斗已开启')
    monkeypatch.setattr('game_hub.native.battle.AutoBattle.ensure',ensure)
    assert port.try_start()=='started'
    assert clicks==['挑战','开始挑战','开始挑战']
    ensure.assert_called_once()


def test_inactive_icon_over_a_bright_sky_reads_off():
    # 2026-11-26 run d44b81e6: auto battle was off over a bright sky and the grey comparison was unsure.
    image=np.zeros((1080,1920,3),dtype=np.uint8)
    image[20:72,1720:1884]=cv2.imread(str(Path(__file__).parent/'fixtures/sr-auto-off-bright-sky-20261126.png'))
    assert auto_state(image) is False


def test_a_gold_icon_fading_in_or_a_yellow_background_never_reads_off():
    for alpha in (.15,.3,.5,.7):
        fading=battle_frame('on')
        fading[26:70,1724:1804]=(fading[26:70,1724:1804]*alpha).astype(np.uint8)
        assert auto_state(fading) is not False
    yellow=battle_frame('off')
    yellow[26:70,1724:1804]=(40,180,230)   # ginkgo foliage behind the icon
    assert auto_state(yellow) is None
