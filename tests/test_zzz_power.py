from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from game_hub.native.calibration import battle_preflight
from game_hub.native.config import NativeCatalog, NativeConfig, task_items
from game_hub.native.session import Attention, Cancelled, Session
from game_hub.native.zzz_power import BatteryState, clear_battery


TARGET = 'zzz:skill:heating-test'


def config(**changes):
    return NativeConfig(game='zzz', tasks=['power'], stage=TARGET,
                        zzz_hold_attack_confirmed=True, **changes)


def fixture_port(battery=250):
    state = {'battery': battery, 'held': False, 'battles': 0}
    events = []
    def event(name):
        events.append(name)
    session = SimpleNamespace(check=Mock(), sleep=lambda seconds: event(('sleep', seconds)),
                              release_left=lambda: (state.update(held=False), event('release')))
    def start():
        assert not state['held']
        state['battery'] -= 60
        state['battles'] += 1
        event('start')
    def press():
        state['held'] = True
        event('press')
    port = SimpleNamespace(
        navigate=Mock(), read_battery=lambda: BatteryState(TARGET, state['battery'], 60),
        start=start, wait_battle_ready=lambda: event('ready'),
        assert_battle=lambda: event('assert_battle'), press_attack=press,
        wait_settlement=lambda: event('settlement'), assert_settlement=Mock(),
        filter_settlement=Mock(), return_to_challenge=lambda: event('return'))
    return port, session, state, events


def test_materials_clear_initial_battery_in_sixty_cost_single_waves():
    port, session, state, events = fixture_port()
    result = clear_battery(port, session, config(), Mock())
    assert state == {'battery': 10, 'held': False, 'battles': 4}
    assert '4 场' in result
    assert events == ['start', 'ready', ('sleep', 1), 'assert_battle',
                      'press', 'settlement', 'release', 'return'] * 4
    port.filter_settlement.assert_not_called()


def test_single_material_trial_never_consumes_the_full_initial_budget():
    port,session,state,events=fixture_port(240)
    result=clear_battery(port,session,config(),Mock(),max_battles=1)
    assert state=={'battery':180,'held':False,'battles':1}
    assert events.count('start')==1
    assert '校准上限' in result and '不足一场' not in result


def test_insufficient_initial_battery_never_starts_or_presses():
    port, session, state, events = fixture_port(59)
    assert '0 场' in clear_battery(port, session, config(), Mock())
    assert state['battles'] == 0 and not events


def test_natural_recovery_does_not_extend_initial_budget():
    port, session, state, _ = fixture_port(120)
    def return_with_recovery():
        state['battery'] += 1
    port.return_to_challenge = return_with_recovery
    clear_battery(port, session, config(), Mock())
    assert state['battles'] == 2 and state['battery'] == 2


@pytest.mark.parametrize('error', [Cancelled(), Attention('失焦'), RuntimeError('识别异常')])
def test_every_exit_releases_attack_and_never_repeats(error):
    port, session, state, events = fixture_port()
    port.wait_settlement = Mock(side_effect=error)
    with pytest.raises(type(error)):
        clear_battery(port, session, config(), Mock())
    assert state['battles'] == 1 and not state['held']
    assert events[-1] == 'release'
    port.filter_settlement.assert_not_called()


def test_post_delay_hud_check_prevents_attack_on_changed_screen():
    port, session, state, events = fixture_port()
    port.assert_battle = Mock(side_effect=Attention('不是战斗画面'))
    with pytest.raises(Attention):
        clear_battery(port, session, config(), Mock())
    assert 'press' not in events and not state['held']


def test_failed_battery_readback_prevents_start():
    port, session, state, _ = fixture_port()
    port.read_battery = lambda: BatteryState(TARGET, 120, 20)
    with pytest.raises(Attention, match='单场消耗'):
        clear_battery(port, session, config(), Mock())
    assert state['battles'] == 0


def test_nonconsumption_after_settlement_stops_next_round():
    port, session, state, _ = fixture_port()
    port.return_to_challenge = lambda: state.update(battery=250)
    with pytest.raises(Attention, match='电量变化'):
        clear_battery(port, session, config(), Mock())
    assert state['battles'] == 1 and not state['held']


def test_excess_consumption_after_settlement_stops_next_round():
    port, session, state, _ = fixture_port()
    port.return_to_challenge = lambda: state.update(battery=170)
    with pytest.raises(Attention, match='电量变化'):
        clear_battery(port, session, config(), Mock())
    assert state['battles'] == 1 and not state['held']


def test_zzz_requires_its_own_consent_and_never_inherits_starrail_calibration():
    with pytest.raises(ValueError, match='自动战斗按键'):
        NativeConfig(game='zzz', tasks=['power'], stage=TARGET, auto_battle_confirmed=True)
    assert battle_preflight(config()) is None
    with pytest.raises(ValueError, match='不设置固定轮数'):
        config(rounds=1)
    with pytest.raises(ValueError, match='尚未收录'):
        NativeConfig(game='zzz', tasks=['power'], stage='sr:a1a6cc12ebdddce7',
                     zzz_hold_attack_confirmed=True)


@pytest.mark.parametrize('failure', [Cancelled(), Attention('timeout')])
def test_uncertain_mouse_down_still_releases_without_cancellation_guard(failure):
    session = Session.__new__(Session)
    session.check = Mock()
    session.wait = Mock(side_effect=failure)
    release = SimpleNamespace(done=True, succeeded=True)
    session.controller = SimpleNamespace(post_touch_down=Mock(), post_touch_up=Mock(return_value=release))
    with pytest.raises(type(failure)):
        session.press_left(960, 540)
    session.controller.post_touch_up.assert_called_once_with(0)
    assert not session._left_held


def test_failed_mouse_up_is_explicit_and_still_pending_for_close_retry():
    session = Session.__new__(Session)
    session._left_held = True
    session.controller = SimpleNamespace(post_touch_up=Mock(return_value=SimpleNamespace(done=True, succeeded=False)))
    with pytest.raises(Attention, match='释放左键'):
        session.release_left()
    assert session._left_held


@pytest.mark.parametrize('held', [False,True])
def test_read_checks_foreground_while_holding_but_preserves_idle_reads(monkeypatch, held):
    from game_hub.native import session as module
    session = Session.__new__(Session)
    session._left_held = held
    session.stopping = lambda:False
    session.deadline = float('inf')
    session.readonly = False
    session.hwnd,session.pid = 100,200
    foreground = Mock(return_value=999)
    dll = Mock(return_value=SimpleNamespace(GetForegroundWindow=foreground))
    monkeypatch.setattr(module.ctypes,'WinDLL',dll)
    monkeypatch.setattr(module,'window_pid',lambda _:200)
    session.controller=SimpleNamespace(post_touch_up=Mock(return_value=SimpleNamespace(done=True,succeeded=True)))
    session.focus=Mock(side_effect=lambda:setattr(foreground,'return_value',100))
    if held:
        session.check()
        session.controller.post_touch_up.assert_called_once_with(0)
        session.focus.assert_called_once()
        assert not session._left_held
    else:
        session.check()
        dll.assert_not_called()


def test_zzz_power_follows_coffee_in_saved_and_queued_task_order(tmp_path, monkeypatch):
    from game_hub.native.adapter import NativeAdapter
    from game_hub.service import Hub
    from game_hub.store import Store
    store = Store(tmp_path / 'data')
    exe = tmp_path / 'fixture.exe'
    exe.write_bytes(b'fixture')
    cfg = config(game_path=str(exe))
    cfg.tasks = ['email', 'shop', 'power', 'coffee', 'signin']
    cfg.coffee = 'fixture'
    cfg.allow_coffee_purchase = True
    assert [t['id'] for t in task_items('zzz', cfg.tasks)] == ['signin','coffee','power','shop','email']
    profile = NativeCatalog(store, 'zzz').save(cfg)
    before = store.setting('native_zzz')
    result = Hub(store).submit(profile['id'], 'only-navigate', ['power'], navigation_only=True)
    run = store.claim()
    assert run['id'] == result['run']['id']
    navigation = Mock(return_value='navigation only')
    engine = SimpleNamespace(navigate_power=navigation, execute=Mock(side_effect=AssertionError('No battle')))
    session = SimpleNamespace(focus=Mock(), check=Mock(), close=Mock())
    monkeypatch.setattr('game_hub.native.adapter.desktop_ready', lambda: (True,''))
    status, _ = NativeAdapter(store, lambda *_: session, lambda *_: engine).execute(run, lambda: False)
    assert status == 'succeeded'
    navigation.assert_called_once()
    assert store.setting('native_zzz') == before


def test_new_disabled_consent_preserves_legacy_digest():
    import hashlib
    import json
    cfg = NativeConfig(game='zzz', tasks=['email'])
    legacy = cfg.model_dump(exclude={'zzz_hold_attack_confirmed','discard_unconfigured_sets','capture_method','zzz_battle_mode','zzz_preset_team','zzz_craft_batteries','zzz_craft_count','zzz_battery_sweep','zzz_sweep_count','sr_quick_farm','skip_unreadable_equipment','equipment_reread_seconds'})
    assert cfg.digest() == hashlib.sha256(json.dumps(legacy, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def test_normal_zzz_run_reaches_shared_engine_without_calibration_flags(tmp_path,monkeypatch):
    from game_hub.native.adapter import NativeAdapter
    from game_hub.service import Hub
    from game_hub.store import Store
    store = Store(tmp_path / 'data')
    exe = tmp_path / 'fixture.exe'
    exe.write_bytes(b'fixture')
    profile = NativeCatalog(store, 'zzz').save(config(game_path=str(exe)))
    Hub(store).submit(profile['id'])
    run = store.claim()
    session=SimpleNamespace(check=Mock(),focus=Mock(),close=Mock())
    factory=Mock(return_value=session)
    engine=SimpleNamespace(execute=Mock(return_value='fixture power'))
    monkeypatch.setattr('game_hub.native.adapter.desktop_ready',lambda:(True,''))
    status,_=NativeAdapter(store,factory,lambda *_:engine).execute(run,lambda:False)
    assert status=='succeeded'
    engine.execute.assert_called_once_with('power')
    session.close.assert_called_once()


@pytest.mark.parametrize('already_list', [False, True])
def test_navigation_selects_only_confirmed_training_and_simulation(monkeypatch, already_list):
    from game_hub.native.session import Word
    from game_hub.native.ui import UI
    from game_hub.native.zzz import ZZZ
    configure = Mock(return_value='navigation confirmed')
    monkeypatch.setattr(ZZZ,'configure_material',configure)
    training = Word('训练', (1144,162,62,32), .99)
    simulation = Word('实战模拟室', (230,474,146,34), .99)
    words = [training, simulation, Word('日常', (956,162,64,38), .99),
             Word('作战', (1332,162,64,38), .99)]
    session = SimpleNamespace(read=lambda: words, click=Mock(), evidence=Mock(), image=None)
    button = Word('前往',(1440,851,72,38))
    material_words = [Word('养成材料',(492,252,116,37)), Word('代理人技能',(540,768,156,36)),
                      button, Word('前往',(1438,641,74,41))]
    if already_list:
        words.extend(material_words)
    prompt = Word('是否立即传送？',(858,508,194,33),.99)
    confirm = Word('确认',(1104,611,52,32),.99)
    next_page = [Word('随机敌人',(380,1016,90,28)), Word('下一步',(1698,1014,76,30)),
                 Word('升温测试',(1164,740,102,32)), Word('共计2轮敌袭',(856,150,210,40)),
                 Word('240/80',(1478,1010,114,34))]
    def click(word):
        if word is simulation:
            words.extend(material_words)
        if word is button:
            words.extend([prompt,confirm])
        if word is confirm:
            words[:] = next_page
    session.click.side_effect = click
    session.sleep = Mock()
    assert ZZZ(UI(session,'zzz',Mock())).navigate_power(TARGET) == 'navigation confirmed'
    clicked = [call.args[0] for call in session.click.call_args_list]
    assert clicked == ([button,confirm] if already_list else [training,simulation,button,confirm])
    assert configure.call_args.args[0]['value'] == TARGET


def test_selected_material_preset_uses_unique_border_not_just_visible_title():
    import cv2
    import numpy as np
    from game_hub.native.session import Word
    from game_hub.native.zzz import selected_preset
    image = np.zeros((1080,1920,3),dtype=np.uint8)
    words = [Word('升温测试',(1164,740,102,32)), Word('风切测试',(478,740,102,32))]
    with pytest.raises(Attention, match='边框'):
        selected_preset(image,words)
    cv2.rectangle(image,(1135,710),(1465,877),(0,240,240),5)
    assert selected_preset(image,words) == '升温测试'
    cv2.rectangle(image,(455,710),(785,877),(0,240,240),5)
    with pytest.raises(Attention, match='边框'):
        selected_preset(image,words)


@pytest.mark.parametrize('initial_cost', [20,40,60,80,100])
def test_material_card_configuration_verifies_sixty_and_never_advances(initial_cost):
    import cv2
    import numpy as np
    from game_hub.native.session import Word
    from game_hub.native.ui import UI
    from game_hub.native.zzz import ZZZ
    from game_hub.native.zzz_power import stage_target
    state = {'editor':False,'cost':initial_cost}
    def read():
        image = np.zeros((1080,1920,3),dtype=np.uint8)
        cost = state['cost']
        words = [Word(f'240/{cost}',(1478,1010,114,34))]
        if state['editor']:
            for index in range(cost//20):
                cv2.rectangle(image,(258,129+155*index),(432,246+155*index),(0,240,240),3)
            words.extend([Word('随机怪物卡',(602,135,100,27)),
                          Word('保存方案',(1670,1012,108,34))])
        else:
            cv2.rectangle(image,(1135,710),(1465,877),(0,240,240),5)
            words.extend([Word('升温测试',(1164,740,102,32)),
                          Word(f'共计{1 if cost<=60 else 2}轮敌袭',(856,150,210,40)),
                          Word('随机敌人',(380,1016,90,28))])
        session.image = image
        return words
    def click(word):
        if word.text == '第一张怪物卡':
            state['editor'] = True
        elif word.text == '移除末张怪物卡':
            state['cost'] -= 20
        elif word.text == '随机怪物卡':
            state['cost'] += 20
        elif word.text == '保存方案':
            state['editor'] = False
        else:
            pytest.fail(f'Unexpected input: {word.text}')
    session = SimpleNamespace(read=read,click=Mock(side_effect=click),evidence=Mock(),image=None)
    ui = UI(session,'zzz',Mock())
    ui.read()
    assert '60 电量' in ZZZ(ui).configure_material(stage_target(TARGET))
    assert state == {'editor':False,'cost':60}
    if initial_cost == 60:
        session.click.assert_not_called()


def test_material_battery_rejects_low_confidence_duplicates_and_wrong_regions():
    from game_hub.native.session import Word
    from game_hub.native.zzz import material_battery
    valid = Word('240/60',(1478,1010,114,34),.99)
    assert material_battery([valid]) == (240,60)
    for words in ([valid,valid], [Word('240/60',valid.box,.94)],
                  [Word('240/60',(100,1010,114,34),.99)], []):
        with pytest.raises(Attention, match='电量读回'):
            material_battery(words)


@pytest.mark.parametrize('screen', ['rename','editor','teleport'])
def test_navigation_does_not_dismiss_preexisting_dialogs_or_unsaved_edits(screen):
    from game_hub.native.session import Word
    from game_hub.native.ui import UI
    from game_hub.native.zzz import ZZZ
    screens = {
        'rename':[Word('模板重命名',(658,366,146,32))],
        'editor':[Word('保存方案',(1670,1012,108,34)),Word('随机怪物卡',(602,135,100,27))],
        'teleport':[Word('是否立即传送？',(858,508,194,33)),Word('确认',(1104,611,52,32))],
    }
    session = SimpleNamespace(read=lambda:screens[screen],click=Mock(),key=Mock())
    with pytest.raises(Attention):
        ZZZ(UI(session,'zzz',Mock())).navigate_power(TARGET)
    session.click.assert_not_called()
    session.key.assert_not_called()


def test_navigation_origin_scope_is_immutable_and_runs_only_in_shared_worker(tmp_path,monkeypatch):
    from fastapi.testclient import TestClient
    from game_hub.app import create_app
    from game_hub.store import Store
    from game_hub.native.adapter import NativeAdapter
    store=Store(tmp_path/'data');exe=tmp_path/'fixture.exe';exe.write_bytes(b'fixture')
    cfg=config(game_path=str(exe));profile=NativeCatalog(store,'zzz').save(cfg)
    before=store.setting('native_zzz')
    body={'profile_id':profile['id'],'task_ids':['power'],'navigation_only':True,
          'navigation_origin':'world','request_key':'origin-test'}
    with TestClient(create_app(store.directory,start_worker=False)) as client:
        response=client.post('/api/runs',json=body);assert response.status_code==200,response.text
        assert client.post('/api/runs',json=body).json()['deduplicated']
        assert client.post('/api/runs',json={**body,'navigation_origin':'material-list'}).status_code==409
        assert client.post('/api/runs',json={**body,'navigation_origin':'material-list','request_key':'other'}).status_code==409
        assert client.post('/api/runs',json={**body,'navigation_only':False}).status_code==400
        assert client.post('/api/runs',json={**body,'navigation_origin':'unknown'}).status_code==422
    run=store.claim();assert run['snapshot']['navigation_origin']=='world'
    session=SimpleNamespace(focus=Mock(),close=Mock(),check=Mock())
    engine=SimpleNamespace(navigate_power=Mock(return_value='只导航'),execute=Mock(side_effect=AssertionError('No battle')))
    monkeypatch.setattr('game_hub.native.adapter.desktop_ready',lambda:(True,''))
    status,_=NativeAdapter(store,lambda *a:session,lambda *a:engine).execute(run,lambda:False)
    assert status=='succeeded';engine.navigate_power.assert_called_once_with(origin='world')
    assert store.setting('native_zzz')==before
    session.close.assert_called_once()
    run['snapshot']['navigation_origin']='unknown'
    factory=Mock(side_effect=AssertionError('No controller for invalid scope'))
    status,_=NativeAdapter(store,session_factory=factory).execute(run,lambda:False)
    assert status=='needs_attention';factory.assert_not_called()


def test_prepare_navigation_origin_returns_only_from_known_material_page(monkeypatch):
    from game_hub.native.session import Word
    from game_hub.native.ui import UI
    from game_hub.native.zzz import ZZZ
    street=Word('街区',(288,37,54,30))
    words=[street,Word('随机敌人',(380,1014,90,30)),Word('240/60',(1476,1008,118,38))]
    state={'world':False}
    session=SimpleNamespace(read=lambda:words,click=Mock(side_effect=lambda _:state.update(world=True)),key=Mock(),sleep=Mock(),image=None)
    ui=UI(session,'zzz',Mock());ui.world=lambda:state['world']
    monkeypatch.setattr('game_hub.native.zzz.selected_preset',lambda *a,**k:'升温测试')
    zzz=ZZZ(ui);zzz._return_world()
    session.click.assert_called_once_with(street);session.key.assert_not_called()
    state['world']=False;words[:]=[street];session.click.reset_mock()
    with pytest.raises(Attention,match='安全返回'):zzz._return_world()
    session.click.assert_not_called();session.key.assert_not_called()


@pytest.mark.parametrize('unknown_after_click',[False,True])
def test_guide_retries_only_ignored_click_while_still_in_confirmed_world(unknown_after_click):
    from game_hub.native.session import Word
    from game_hub.native.ui import UI
    from game_hub.native.zzz import ZZZ
    state={'page':'world','clicks':0}
    tabs=[Word('训练',(1144,162,62,32)),Word('日常',(956,162,64,38))]
    entry=Word('guide',(1531,60,48,43))
    def click(word):
        state['clicks']+=1
        if unknown_after_click:state['page']='unknown'
        elif state['clicks']==2:state['page']='guide'
    session=SimpleNamespace(read=lambda:tabs if state['page']=='guide' else [],sleep=Mock(),click=Mock(side_effect=click))
    ui=UI(session,'zzz',Mock());ui.world=lambda:state['page']=='world';ui.locate=lambda *a:entry
    def wait(predicate,label,**kwargs):
        ui.read()
        if predicate():return True
        raise Attention('等待画面超时：'+label)
    ui.wait=wait
    if unknown_after_click:
        with pytest.raises(Attention):ZZZ(ui)._open_guide()
        assert state['clicks']==1
    else:
        ZZZ(ui)._open_guide();assert state['clicks']==2


@pytest.mark.parametrize('world,label,matches,opened',[
    (True,'F2',1,True),                # run 015f25f0: icon .796 against a bright street, "F2" read under it
    (True,'F3',1,False),               # no matching key cap: neither key nor click
    (True,'F2',2,False),               # ambiguous weak icon
    (True,'F2',0,False),
    (False,'F2',1,False),              # weak icon outside the confirmed world is never used
])
def test_a_dim_guide_icon_opens_only_with_its_f2_key_cap_and_only_by_key(world,label,matches,opened):
    from game_hub.native.session import Word
    from game_hub.native.ui import UI
    from game_hub.native.zzz import ZZZ
    state={'guide':False}
    tabs=[Word('训练',(1144,162,62,32)),Word('日常',(956,162,64,38))]
    icon=Word('zzz_normal_world_compendium',(1531,60,48,43),.796)
    session=SimpleNamespace(read=lambda:tabs if state['guide'] else [],sleep=Mock(),click=Mock(),evidence=Mock(),
        key=Mock(side_effect=lambda *a:state.update(guide=True)),
        template=Mock(return_value=[icon]*matches),ocr_region=Mock(return_value=[Word(label,(1540,115,30,24),.998)]))
    ui=UI(session,'zzz',Mock());ui.world=lambda:world and not state['guide'];ui.locate=lambda *a:None
    if opened:
        ZZZ(ui)._open_guide()
        session.template.assert_called_once_with('zzz_normal_world_compendium',[1440,29,1679,113],threshold=.6)
        session.ocr_region.assert_called_once_with((1527,108,1583,150),threshold=.85)
        session.key.assert_called_once_with(0x71)
    else:
        with pytest.raises(Attention,match='快捷手册入口'):ZZZ(ui)._open_guide()
        session.key.assert_not_called()
    session.click.assert_not_called()


@pytest.mark.parametrize('label,score,use_key',[('F2',.976,True),('F2',.88,True),('F2',.80,False),('F3',.99,False)])
def test_guide_uses_only_high_confidence_observed_f2_label(label,score,use_key):
    from game_hub.native.session import Word
    from game_hub.native.ui import UI
    from game_hub.native.zzz import ZZZ
    state={'guide':False}
    def enter(*args):state['guide']=True
    tabs=[Word('训练',(1144,162,62,32)),Word('日常',(956,162,64,38))]
    session=SimpleNamespace(read=lambda:tabs if state['guide'] else [],sleep=Mock(),
        click=Mock(side_effect=enter),key=Mock(side_effect=enter),evidence=Mock(),
        ocr_region=Mock(return_value=[Word(label,(1610,110,70,40),score)]))
    ui=UI(session,'zzz',Mock());ui.world=lambda:not state['guide'];ui.locate=lambda *a:Word('guide',(1531,60,48,43))
    ZZZ(ui)._open_guide()
    session.ocr_region.assert_called_once_with((1527,108,1583,150),threshold=.85)
    assert bool(session.key.call_count)==use_key
    if use_key:session.key.assert_called_once_with(0x71);session.click.assert_not_called()
    else:session.key.assert_not_called();session.click.assert_called_once()
