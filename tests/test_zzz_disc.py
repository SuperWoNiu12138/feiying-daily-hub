from pathlib import Path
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
from game_hub.native.zzz_disc import DiscPort, load_disc_trial, load_disc_recovery
import json


@pytest.mark.parametrize('same_set',[True,False])
def test_high_confidence_truncated_title_needs_padded_name_and_independent_set(tmp_path,same_set):
    from game_hub.native.disc_reward import DiscRewards
    words=[Word('主属性',(624,420,62,28),.99),Word('副属性',(624,516,62,27),.99),
           Word('套装效果',(626,663,76,27),.99),Word('木鸟电音[2]',(626,240,244,41),.957263),
           Word('啄木鸟电音' if same_set else '自由蓝调',(640,708,104,28),.99382)]
    def read(rect):
        values={(626,240,870,281):('木鸟电音[2]',.957263),
                (626,240,810,281):('木鸟电音',.998406),
                (620,236,814,285):('啄木鸟电音',.995255),
                (645,344,666,366):('2',.996849)}
        text,score=values.get(rect,('',0))
        return [Word(text,(rect[0],rect[1],rect[2]-rect[0],rect[3]-rect[1]),score)]
    session=SimpleNamespace(ocr_region=read,directory=tmp_path,key=Mock(),click=Mock())
    ui=UI(session,'zzz',Mock());ui.words=words
    rewards=DiscRewards(SimpleNamespace(u=ui,s=session))
    found=rewards.detail()
    if same_set:
        assert found and len(ui.targets(r'啄木鸟电音\[2\]'))==1
        item_title=ui.targets(r'啄木鸟电音\[2\]')[0]
        assert item_title.score>=.99
    else:
        assert not found
    session.key.assert_not_called();session.click.assert_not_called()


@pytest.mark.parametrize('after,accepted',[(74,True),(75,True),(73,False),(76,False)])
def test_delayed_recovery_compares_return_balance_with_fresh_settlement_read(tmp_path,after,accepted):
    port=battery_port(tmp_path,[])
    port.current={'state':'filtered','before':128,'cost':60,'resume_settlement_available':74}
    port.proof={'initial_available':188,'total_budget':3,'battles':[{},port.current]}
    port.read_battery=Mock(return_value=SimpleNamespace(available=after))
    port.save=Mock();port.capture=Mock()
    if accepted:
        port.reconcile_returned()
        assert port.current['before']==128 and port.current['after']==after
        assert port.current['state']=='returned' and port.proof['total_budget']==3
        assert len(port.proof['battles'])==2
    else:
        with pytest.raises(Attention):port.reconcile_returned()
        assert port.current['state']=='filtered'


@pytest.mark.parametrize('available,accepted',[(75,True),(68,True),(67,False)])
def test_stale_settlement_balance_does_not_expand_or_block_remaining_original_budget(tmp_path,available,accepted):
    port=battery_port(tmp_path,[])
    port.current={'state':'filtered','before':128,'cost':60,'resume_settlement_available':68}
    port.proof={'source_resume':'b'*32,'initial_available':188,'total_budget':3,
                'battles':[{'before':188,'cost':60,'state':'returned','after':128},port.current]}
    port.read_battery=Mock(return_value=SimpleNamespace(available=available))
    port.save=Mock();port.capture=Mock()
    if accepted:
        port.reconcile_returned()
        assert port.current['state']=='returned' and port.current['after']==available
        assert port.current['before']==128 and port.current['resume_settlement_available']==68
        assert port.proof['total_budget']-len(port.proof['battles'])==1
        assert port.proof['initial_available']==188
    else:
        with pytest.raises(Attention):port.reconcile_returned()
        assert port.current['state']=='filtered'


def test_surplus_return_balance_never_authorizes_an_expanded_recovery_budget(tmp_path):
    port=battery_port(tmp_path,[])
    port.current={'state':'filtered','before':128,'cost':60,'resume_settlement_available':68}
    port.proof={'source_resume':'b'*32,'initial_available':188,'total_budget':4,
                'battles':[{'before':188,'cost':60,'state':'returned'},port.current]}
    port.read_battery=Mock(return_value=SimpleNamespace(available=240))
    port.save=Mock();port.capture=Mock()
    with pytest.raises(Attention):port.reconcile_returned()
    assert port.current['state']=='filtered'


@pytest.mark.parametrize('failure',['incomplete','title','identity'])
def test_disc_read_retries_observation_only_and_never_swallows_identity_change(failure):
    from game_hub.native.disc_reward import DiscRewards
    s=SimpleNamespace(sleep=Mock(),key=Mock(),click=Mock())
    ui=SimpleNamespace(s=s,log=Mock())
    rewards=DiscRewards(SimpleNamespace(u=ui,s=s))
    message={'incomplete':'驱动盘信息或已有锁/弃状态未完整可靠识别，保留并停止，不继续挑战',
             'title':'驱动盘套装/盘位标题未唯一识别，未标记',
             'identity':'当前S盘指纹与原场记录不同，不标记或继续'}[failure]
    rewards._read_item_once=Mock(side_effect=[Attention(message),'complete'])
    if failure!='identity':
        assert rewards.read_item()=='complete'
        assert rewards._read_item_once.call_count==2
    else:
        with pytest.raises(Attention,match='指纹'):
            rewards.read_item()
        assert rewards._read_item_once.call_count==1
    s.click.assert_not_called();s.key.assert_not_called()


def test_disc_incomplete_observation_has_finite_retry_limit():
    from game_hub.native.disc_reward import DiscRewards
    s=SimpleNamespace(sleep=Mock(),key=Mock(),click=Mock())
    rewards=DiscRewards(SimpleNamespace(u=SimpleNamespace(s=s,log=Mock()),s=s))
    rewards._read_item_once=Mock(side_effect=Attention('驱动盘信息或已有锁/弃状态未完整可靠识别，保留并停止，不继续挑战'))
    with pytest.raises(Attention,match='保留并停止'):
        rewards.read_item()
    assert rewards._read_item_once.call_count==3
    s.click.assert_not_called();s.key.assert_not_called()


def _disc_rewards(icon_kind=None,words=()):
    import cv2
    import numpy as np
    from game_hub.native.session import ASSETS
    from game_hub.native.disc_reward import DiscRewards
    image=np.zeros((1080,1920,3),dtype=np.uint8)
    if icon_kind is not None:
        template=cv2.imread(str(ASSETS/'image'/(icon_kind+'.png')))
        x=702 if 'lock' in icon_kind else 631
        image[835:885,x:x+49]=template
    s=SimpleNamespace(image=image)
    ui=UI(s,'zzz',Mock())
    ui.words=list(words)
    return DiscRewards(SimpleNamespace(u=ui,s=s))


def test_discard_state_is_read_from_caption_text_first():
    # Live 2026-10-24: caption "）解除弃置" at .921 (leading noise glyph) is still an active discard.
    rewards=_disc_rewards(words=[Word('）解除弃置',(862,945,96,27),.921)])
    assert rewards.icon_state('discard')==(True,True)
    rewards=_disc_rewards(words=[Word('R弃置',(862,945,96,27),.97)])
    assert rewards.icon_state('discard')==(False,True)
    rewards=_disc_rewards(words=[Word('T解除锁定',(968,943,124,33),.99)])
    assert rewards.icon_state('lock')==(True,True)
    rewards=_disc_rewards(words=[Word('锁定',(1042,948,46,22),.996)])
    assert rewards.icon_state('lock')==(False,True)


def test_icon_is_only_the_fallback_when_the_caption_is_unreadable():
    assert _disc_rewards('zzz_disc_discarded').icon_state('discard')==(True,True)
    assert _disc_rewards('zzz_disc_not_discarded').icon_state('discard')==(False,True)
    assert _disc_rewards('zzz_disc_locked').icon_state('lock')==(True,True)
    assert _disc_rewards('zzz_disc_unlocked').icon_state('lock')==(False,True)
    # Low-confidence or out-of-place captions never count as text.
    weak=_disc_rewards('zzz_disc_discarded',[Word('解除弃置',(862,945,96,27),.7)])
    assert weak.icon_state('discard')==(True,True)
    elsewhere=_disc_rewards(None,[Word('解除弃置',(100,100,96,27),.99)])
    assert elsewhere.icon_state('discard')==(True,False)


def test_caption_and_icon_that_contradict_each_other_protect_the_item():
    # Text says "解除弃置" (discarded) but the icon is the not-discarded one: stop, never guess.
    conflict=_disc_rewards('zzz_disc_not_discarded',[Word('R解除弃置',(862,945,96,27),.98)])
    assert conflict.icon_state('discard')==(True,False)
    conflict=_disc_rewards('zzz_disc_locked',[Word('T锁定',(1042,948,46,22),.98)])
    assert conflict.icon_state('lock')==(True,False)


def test_nothing_readable_or_duplicate_captions_are_unreliable():
    assert _disc_rewards().icon_state('discard')==(True,False)
    twice=_disc_rewards(None,[Word('R弃置',(862,945,96,27),.98),Word('解除弃置',(870,950,90,20),.98)])
    assert twice.icon_state('discard')==(True,False)

@pytest.mark.parametrize('suffix_score,expected',[(.988221,True),(.94,False)])
def test_disc_title_uses_independent_suffix_when_five_badge_reads_as_s(tmp_path,suffix_score,expected):
    from game_hub.native.disc_reward import DiscRewards
    words=[Word('主属性',(624,420,62,28),.99),Word('副属性',(624,516,64,27),.99),
           Word('套装效果',(624,663,78,27),.99),Word('极地重金属[5】',(626,240,246,41),.889),
           Word('极地重金属',(642,708,102,28),.997)]
    def region(rect):
        values={(626,240,872,281):('极地重金属[5]',.908687),
                (626,240,812,281):('极地重金属',.99742),
                (645,344,666,366):('S',.61543),
                (807,240,872,281):('[5]',suffix_score)}
        text,score=values[rect]
        return [Word(text,(rect[0],rect[1],rect[2]-rect[0],rect[3]-rect[1]),score)]
    s=SimpleNamespace(ocr_region=region,directory=tmp_path,key=Mock(),click=Mock())
    ui=UI(s,'zzz',Mock());ui.words=words
    rewards=DiscRewards(SimpleNamespace(u=ui,s=s))
    assert rewards.detail() is expected
    if expected:
        assert ui.targets(r'极地重金属\[5\]')
        assert json.loads((tmp_path/'zzz-disc-title-confirmation.json').read_text(encoding='utf-8'))['slot_source']=='bracketed-title-suffix'
    s.key.assert_not_called();s.click.assert_not_called()


def test_navigation_scrolls_partial_target_row_before_using_its_own_button(monkeypatch):
    header=[Word('训练',(1144,162,62,32)),Word('区域巡防',(244,583,118,34)),
            Word('驱动盘',(494,254,90,35))]
    clipped=Word('锐牙与钝斧',(542,897,154,36))
    wrong=Word('前往',(1440,772,72,39))
    target=Word('锐牙与钝斧',(542,600,154,36),.946682)
    own=Word('前往',(1440,680,72,39))
    frames=[header+[clipped,wrong,Word('60',(1476,907,34,22))]]
    session=SimpleNamespace(read=lambda:frames[0],click=Mock(),swipe=Mock(),sleep=Mock(),evidence=Mock())
    session.swipe.side_effect=lambda *_:frames.__setitem__(0,header+[target,own,Word('60',(1476,610,34,22))])
    session.click.side_effect=lambda w: (_ for _ in ()).throw(Attention('stop before teleport')) if w==own else None
    ui=UI(session,'zzz',Mock());ui.read();ui.back_world=Mock();ui.wait=Mock()
    port=DiscPort(ui,NativeConfig(game='zzz',stage='zzz:disc:c3b64a6978c7449b'))
    for name in ('settings_page','team','disc_list','teleport_dialog'):
        setattr(port,name,Mock(return_value=False))
    monkeypatch.setattr('game_hub.native.zzz.ZZZ._open_guide',lambda _:None)
    with pytest.raises(Attention,match='stop before teleport'):
        port.navigate()
    session.swipe.assert_called_once()
    clicked=[call.args[0] for call in session.click.call_args_list]
    assert own in clicked and wrong not in clicked


def saved(tmp_path,stage='zzz:disc:c3b64a6978c7449b'):
    exe=tmp_path/'fixture.exe'
    exe.write_bytes(b'fixture')
    store=Store(tmp_path/'data')
    config=NativeConfig(game='zzz',game_path=str(exe),tasks=['power'],stage=stage,
                        zzz_hold_attack_confirmed=True,filter_equipment=False)
    return store,NativeCatalog(store,'zzz').save(config)


def test_disc_calibration_same_worker_dispatch_snapshot_and_saved_config(tmp_path,monkeypatch):
    store,profile=saved(tmp_path)
    before=store.setting('native_zzz')
    hub=Hub(store)
    result=hub.submit(profile['id'],'disc',['power'],zzz_disc_check='navigate')
    assert hub.submit(profile['id'],'disc',['power'],zzz_disc_check='navigate')['deduplicated']
    with pytest.raises(Conflict):
        hub.submit(profile['id'],'disc',['power'])
    with pytest.raises(Conflict):
        hub.submit(profile['id'],'other',['power'])
    run=store.claim()
    assert run['id']==result['run']['id']
    session=SimpleNamespace(focus=Mock(),check=Mock(),close=Mock())
    check=Mock(return_value='only navigation')
    engine=SimpleNamespace(check_zzz_disc=check,execute=Mock(side_effect=AssertionError('not daily')))
    monkeypatch.setattr('game_hub.native.adapter.desktop_ready',lambda:(True,''))
    assert NativeAdapter(store,lambda *_:session,lambda *_:engine).execute(run,lambda:False)==('succeeded','only navigation')
    check.assert_called_once_with('navigate')
    assert store.setting('native_zzz')==before
    session.close.assert_called_once()


@pytest.mark.parametrize('changes',[
    {'navigation_only':True},{'settlement_inspect':True},{'settlement_apply':True},
    {'battle_check':True},{'navigation_origin':'world'},{'zzz_material_check':'team'},
    {'zzz_trial_id':'a'*32},{'task_ids':['email']},{'zzz_disc_check':'remaining'},
])
def test_disc_rejects_mixed_or_unimplemented_modes_before_queue(tmp_path,changes):
    store,profile=saved(tmp_path)
    with pytest.raises(ValueError):
        Hub(store).submit(profile['id'],**{'task_ids':['power'],'zzz_disc_check':'navigate',**changes})
    assert not store.runs()


def test_disc_rejects_material_target_and_unknown_api_mode(tmp_path):
    store,profile=saved(tmp_path,'zzz:skill:heating-test')
    with pytest.raises(ValueError):
        Hub(store).submit(profile['id'],task_ids=['power'],zzz_disc_check='navigate')
    with TestClient(create_app(store.directory,start_worker=False)) as client:
        assert client.post('/api/runs',json={'profile_id':profile['id'],'task_ids':['power'],
                                           'zzz_disc_check':'all'}).status_code==422
    assert not store.runs()


def test_material_target_takes_the_battery_probe_through_hub_and_adapter(tmp_path,monkeypatch):
    store,profile=saved(tmp_path,'zzz:skill:heating-test')
    result=Hub(store).submit(profile['id'],task_ids=['power'],zzz_disc_check='sweep_probe')
    run=store.claim()
    assert run['id']==result['run']['id']
    session=SimpleNamespace(focus=Mock(),check=Mock(),close=Mock())
    check=Mock(return_value='probe')
    engine=SimpleNamespace(check_zzz_disc=check,execute=Mock(side_effect=AssertionError('not daily')))
    monkeypatch.setattr('game_hub.native.adapter.desktop_ready',lambda:(True,''))
    assert NativeAdapter(store,lambda *_:session,lambda *_:engine).execute(run,lambda:False)==('succeeded','probe')
    check.assert_called_once_with('sweep_probe')


def test_disc_adapter_revalidates_forged_scope_without_connecting(tmp_path):
    store,profile=saved(tmp_path)
    Hub(store).submit(profile['id'],task_ids=['power'],zzz_disc_check='navigate')
    run=store.claim()
    run['snapshot']['zzz_disc_check']='remaining'
    connect=Mock(side_effect=AssertionError('must not connect'))
    status,message=NativeAdapter(store,connect).execute(run,lambda:False)
    assert status=='needs_attention'
    assert '范围无效' in message
    connect.assert_not_called()


def test_disc_auto_dismantle_requires_exact_on_and_blue_a_selection(tmp_path):
    import numpy as np
    store,profile=saved(tmp_path)
    config=NativeConfig.model_validate(NativeCatalog(store,'zzz').validate(profile)['config'])
    session=SimpleNamespace(directory=tmp_path,image=np.zeros((1080,1920,3),dtype=np.uint8),
                            ocr_region=Mock(return_value=[Word('ON',(1180,474,50,30),.99)]))
    session.image[580:615,980:1280]=(255,145,0)
    ui=UI(session,'zzz',lambda _:None)
    ui.words=[Word('自动拆解',(608,335,122,42),.99),
              Word('结算驱动盘时自动拆解',(650,472,230,34),.99),
              Word('确认',(934,720,54,32),.99),
              Word('A及以下',(1092,583,74,30),.99)]
    port=DiscPort(ui,config)
    port.check_settings()
    assert 'A及以下' in port.proof['auto_dismantle']
    session.image[:]=0
    with pytest.raises(Attention):
        port.check_settings()
    session.image[580:615,980:1280]=(255,145,0)
    session.ocr_region.return_value=[Word('OFF',(1180,474,50,30),.99)]
    with pytest.raises(Attention):
        port.check_settings()


def test_disc_single_always_releases_and_never_returns_or_repeats(tmp_path):
    store,profile=saved(tmp_path)
    config=NativeConfig.model_validate(NativeCatalog(store,'zzz').validate(profile)['config'])
    session=SimpleNamespace(directory=tmp_path,evidence=Mock(),sleep=Mock(),release_left=Mock())
    ui=SimpleNamespace(s=session,click=Mock())
    port=DiscPort(ui,config)
    port.navigate=Mock()
    port.verify_team=Mock(return_value=270)
    port.wait_battle_ready=Mock()
    port.assert_battle=Mock()
    port.press_attack=Mock()
    port.wait_settlement=Mock(side_effect=Attention('test timeout'))
    with pytest.raises(Attention,match='test timeout'):
        port.single()
    session.release_left.assert_called_once()
    ui.click.assert_called_once_with('出战',(1600,970,1880,1060))
    port.wait_settlement.side_effect=None
    port.assert_settlement=Mock()
    with pytest.raises(Attention,match='未进入下一场'):
        port.single()
    assert all(c.args[0]=='出战' for c in ui.click.call_args_list)


def test_disc_remaining_requires_original_successful_settlement_and_one_use_budget(tmp_path):
    store,profile=saved(tmp_path)
    Hub(store).submit(profile['id'],task_ids=['power'],zzz_disc_check='single')
    source=store.claim()
    store.finish(source['id'],'needs_attention','fixture settlement')
    folder=store.directory/'native-runs'/source['id']
    folder.mkdir(parents=True)
    path=folder/'zzz-disc-result.json'
    proof={'stage':source['snapshot']['config']['stage'],'initial_available':270,
           'battles':[{'before':270,'cost':60,'state':'settlement','attacks':1,'restarts':0}]}
    path.write_text(json.dumps(proof),encoding='utf-8')
    config=source['snapshot']['config']
    assert load_disc_trial(store,source['id'],profile['id'],config)['initial_available']==270
    with pytest.raises(ValueError,match='尚未验证'):
        load_disc_trial(store,source['id'],profile['id'],config,mode='remaining')
    with pytest.raises(ValueError):
        load_disc_trial(store,source['id'],profile['id'],{**config,'rounds':8})
    proof['continuation_run']='b'*32
    path.write_text(json.dumps(proof),encoding='utf-8')
    with pytest.raises(ValueError,match='已经继续'):
        load_disc_trial(store,source['id'],profile['id'],config)


def test_remaining_uses_initial_four_battle_budget_not_recovered_battery(tmp_path):
    store,profile=saved(tmp_path)
    config=NativeConfig.model_validate(NativeCatalog(store,'zzz').validate(profile)['config'])
    config=config.model_copy(update={'filter_equipment':True})
    source='a'*32
    root=tmp_path/'runs'
    folder=root/'current'
    folder.mkdir(parents=True)
    original=root/source
    original.mkdir()
    proof={'stage':config.stage,'initial_available':270,'battles':[{'before':270,'cost':60,'state':'settlement'}],
           'settlement_fingerprints':{'0':'fp'}}
    (original/'zzz-disc-result.json').write_text(json.dumps(proof),encoding='utf-8')
    port=DiscPort(SimpleNamespace(s=SimpleNamespace(directory=folder)),config)
    port.filter_settlement=Mock()
    port.return_to_challenge=Mock()
    port.read_battery=Mock(side_effect=[SimpleNamespace(available=n) for n in (214,214,154,94)])
    port.fight_one=Mock()
    assert '共4场' in port.remaining({**proof,'source_run':source})
    assert port.fight_one.call_count==3
    assert port.return_to_challenge.call_count==4
    assert json.loads((original/'zzz-disc-result.json').read_text())['continuation_run']=='current'
    with pytest.raises(Attention,match='已被领取'):
        port.remaining({**proof,'source_run':source})


def battery_port(tmp_path, words, local=()):
    store,profile=saved(tmp_path)
    config=NativeConfig.model_validate(NativeCatalog(store,'zzz').validate(profile)['config'])
    session=SimpleNamespace(directory=tmp_path,ocr_region=Mock(return_value=local))
    ui=SimpleNamespace(s=session,words=words,read=Mock())
    port=DiscPort(ui,config)
    port.entry=Mock(return_value=True)
    return port


def test_disc_battery_low_confidence_requires_same_frame_unique_exact_confirmation(tmp_path):
    word=Word(' 97/60 ',(1430,1006,116,42),.903895)
    port=battery_port(tmp_path,[word],[Word('97/60',(1460,1010,85,36),.998)])
    assert port.read_battery().available==97
    assert port.s.ocr_region.call_count==2
    port.entry.return_value=False
    port.s.ocr_region.reset_mock()
    with pytest.raises(Attention):
        port.read_battery()
    port.s.ocr_region.assert_not_called()


@pytest.mark.parametrize('local',[
    [],[Word('97/60',(1460,1010,85,36),.94)],
    [Word('98/60',(1460,1010,85,36),.99)],
    [Word('97/50',(1460,1010,85,36),.99)],
    [Word('97/60',(1460,1010,85,36),.99)]*2,
    [Word('97/60',(1460,1010,85,36),.99),Word('98/60',(1460,1010,85,36),.99)],
])
def test_disc_battery_rejects_low_ambiguous_or_conflicting_local_readings(tmp_path,local):
    port=battery_port(tmp_path,[Word('97/60',(1430,1006,116,42),.90)],local)
    with pytest.raises(Attention):
        port.read_battery()


def test_disc_battery_does_not_fallback_when_whole_frame_is_ambiguous(tmp_path):
    word=Word('97/60',(1430,1006,116,42),.99)
    port=battery_port(tmp_path,[word,word],[word])
    with pytest.raises(Attention):
        port.read_battery()
    port.s.ocr_region.assert_not_called()


def recovery_fixture(tmp_path):
    store,profile=saved(tmp_path)
    config=NativeCatalog(store,'zzz').validate(profile)['config']
    profile={**profile,'config':config}
    run_id='b'*32
    parent_id='a'*32
    folder=store.directory/'native-runs'/run_id
    folder.mkdir(parents=True)
    parent=folder.parent/parent_id
    parent.mkdir()
    (parent/'zzz-disc-result.json').write_text(json.dumps(
        {'initial_available':270,'recovery_run':run_id}),encoding='utf-8')
    proof={'stage':config['stage'],'initial_available':270,'total_budget':4,'source_trial':'c'*32,
           'battles':[{'before':270,'cost':60,'state':'returned','after':215},
                      {'before':215,'cost':60,'state':'filtered','fingerprints':{'0':'fp'}}]}
    path=folder/'zzz-disc-result.json'
    path.write_text(json.dumps(proof),encoding='utf-8')
    source={'profile_id':profile['id'],'status':'needs_attention',
            'snapshot':{'zzz_disc_check':'recover','config':config,'zzz_trial_id':parent_id}}
    fake=SimpleNamespace(directory=store.directory,run=Mock(return_value=source))
    return fake,profile,run_id,path,proof,source


@pytest.mark.parametrize('balance',[160,None])
def test_recover_observes_current_settlement_before_return_without_rebuilding_budget(tmp_path,balance):
    store,profile,run_id,path,proof,source=recovery_fixture(tmp_path)
    trial=load_disc_recovery(store,run_id,profile['id'],profile['config'])
    folder=path.parent.parent/('d'*32);folder.mkdir()
    session=SimpleNamespace(directory=folder,read=Mock(),key=Mock(),click=Mock())
    ui=UI(session,'zzz',Mock());ui.read=Mock();ui.wait=Mock()
    ui.words=[] if balance is None else [Word('160/60',(1104,1016,84,28),.999)]
    port=DiscPort(ui,NativeConfig.model_validate(profile['config']))
    port.disc_list=Mock(return_value=False)
    port.filter_settlement=Mock(side_effect=lambda **_:port.current.update(state='filtered'))
    port.return_to_challenge=Mock()
    port.finish_budget=Mock(return_value='remaining fixed budget')
    if balance is None:
        with pytest.raises(Attention,match='电量无法唯一'):
            port.recover(trial)
        port.return_to_challenge.assert_not_called();port.finish_budget.assert_not_called()
    else:
        assert port.recover(trial)=='remaining fixed budget'
        assert port.current['before']==215 and port.current['resume_settlement_available']==160
        assert port.proof['initial_available']==270 and port.proof['total_budget']==4
        assert len(port.proof['battles'])==2
        port.return_to_challenge.assert_called_once()
    session.key.assert_not_called();session.click.assert_not_called()


def test_disc_recovery_requires_claimed_parent_and_saved_config(tmp_path):
    store,profile,run_id,path,proof,source=recovery_fixture(tmp_path)
    assert load_disc_recovery(store,run_id,profile['id'],profile['config'])['total_budget']==4
    with pytest.raises(ValueError):
        load_disc_recovery(store,run_id,profile['id'],{**profile['config'],'rounds':8})
    parent=path.parent.parent/source['snapshot']['zzz_trial_id']/'zzz-disc-result.json'
    parent.write_text(json.dumps({'initial_available':270,'recovery_run':'d'*32}),encoding='utf-8')
    with pytest.raises(ValueError,match='所有者'):
        load_disc_recovery(store,run_id,profile['id'],profile['config'])


@pytest.mark.parametrize('regular',[False,True])
def test_recovery_adopts_latest_rules_without_changing_original_budget_or_records(tmp_path,regular):
    import copy
    store,profile,run_id,path,proof,source=recovery_fixture(tmp_path)
    if regular:
        source['snapshot']={'engine':'native','config':profile['config'],'selected_tasks':['power']}
        proof.pop('source_trial')
        path.write_text(json.dumps(proof),encoding='utf-8')
    original_source=copy.deepcopy(source)
    original_bytes=path.read_bytes()
    current={**profile['config'],'rules':[{'name':'current','sets':['灵魂摇滚'],
                                         'required':['暴击率'],'any_of':[],'minimum_matches':0}]}
    recovered=load_disc_recovery(store,run_id,profile['id'],current)
    assert recovered['initial_available']==270 and recovered['total_budget']==4
    assert len(recovered['battles'])==2 and recovered['battles'][0]['state']=='returned'
    assert recovered['source_run']==run_id
    assert source==original_source and path.read_bytes()==original_bytes


@pytest.mark.parametrize('key,value',[
    ('stage','zzz:disc:other'),('game_path','other.exe'),('window_title','other'),
    ('rounds',8),('allow_partial_discard',True),('discard_unconfigured_sets',True),
    ('filter_equipment',True),('zzz_hold_attack_confirmed',False)])
def test_changed_rules_do_not_allow_recovery_to_change_execution_or_discard_switches(tmp_path,key,value):
    store,profile,run_id,path,proof,source=recovery_fixture(tmp_path)
    assert profile['config'][key]!=value
    current={**profile['config'],'rules':[{'name':'new'}],key:value}
    with pytest.raises(ValueError,match='配置'):
        load_disc_recovery(store,run_id,profile['id'],current)


@pytest.mark.parametrize('change',[{}, {'total_budget':6}, {'recovery_run':'d'*32},
    {'battles':[{'before':320,'cost':60,'state':'starting'}]},
    {'battles':[{'before':300,'cost':60,'state':'settlement'}]}])
def test_regular_disc_failure_reuses_original_budget_once(tmp_path,change):
    store,profile,run_id,path,_,source=recovery_fixture(tmp_path)
    source['snapshot']={'engine':'native','config':profile['config'],
                        'selected_tasks':['coffee','power','shop']}
    proof={'stage':profile['config']['stage'],'initial_available':320,'total_budget':5,
           'battles':[{'before':320,'cost':60,'state':'settlement'}]}
    path.write_text(json.dumps({**proof,**change}),encoding='utf-8')
    if change:
        with pytest.raises(ValueError):load_disc_recovery(store,run_id,profile['id'],profile['config'])
    else:
        result=load_disc_recovery(store,run_id,profile['id'],profile['config'])
        assert result['initial_available']==320 and result['total_budget']==5


@pytest.mark.parametrize('missing',[None,0,1,2])
def test_stylized_settlement_title_requires_independent_reliable_anchors(tmp_path,missing):
    port=battery_port(tmp_path,[])
    anchors=[Word('完成',(1672,1014,60,32),.99877),
             Word('再来一次',(1320,1012,110,36),.997943),
             Word('完成区域巡防',(136,680,134,28),.995406)]
    ui=UI(port.s,'zzz',Mock())
    ui.words=[Word('挑战结果',(746,180,428,84),.810042)]+[w for i,w in enumerate(anchors) if i!=missing]
    port.u=ui
    assert bool(port.settlement())==(missing is None)


@pytest.mark.parametrize('missing',[None,0,1,2,3,4,5])
def test_missing_heading_characters_need_complete_structural_settlement_identity(tmp_path,missing):
    port=battery_port(tmp_path,[])
    anchors=[Word('完成',(1672,1014,60,32),.99),Word('再来一次',(1320,1012,110,36),.99),
             Word('完成区域巡防',(136,680,134,28),.99),Word('总计用时：',(96,623,104,28),.99),
             Word('通关时长不超过4分钟',(132,736,216,28),.99),
             Word('通关时长不超过2分钟',(134,790,212,29),.99)]
    ui=UI(port.s,'zzz',Mock())
    ui.words=[Word('挑结果',(746,180,428,84),.974348)]+[w for i,w in enumerate(anchors) if i!=missing]
    port.u=ui
    assert bool(port.settlement())==(missing is None)


@pytest.mark.parametrize('change',[
    {'recovery_run':'d'*32},{'total_budget':5},
    {'battles':[{'before':270,'cost':60,'state':'attacking'}]},
    {'battles':[{'before':270,'cost':60,'state':'filtered'},
                {'before':210,'cost':60,'state':'settlement'}]},
])
def test_disc_recovery_rejects_used_claim_expanded_budget_or_unfinished_battle(tmp_path,change):
    store,profile,run_id,path,proof,_=recovery_fixture(tmp_path)
    path.write_text(json.dumps({**proof,**change}),encoding='utf-8')
    with pytest.raises(ValueError):
        load_disc_recovery(store,run_id,profile['id'],profile['config'])


@pytest.mark.parametrize('available,accepted',[(260,True),(261,True),(262,False),(259,False)])
def test_recovered_overflow_battery_is_reconciled_from_actual_start_not_fixed_cap(tmp_path,available,accepted):
    port=battery_port(tmp_path,[])
    port.current={'state':'filtered','before':320,'source_original':True}
    port.proof={'battles':[port.current]}
    port.read_battery=Mock(return_value=SimpleNamespace(available=available))
    port.save=Mock();port.capture=Mock()
    if accepted:
        port.reconcile_returned()
        assert port.current['state']=='returned' and port.current['after']==available
    else:
        with pytest.raises(Attention):port.reconcile_returned()
        assert port.current['state']=='filtered'


def test_disc_return_reselects_saved_target_before_battery_reconciliation(tmp_path):
    port=battery_port(tmp_path,[])
    port.c=port.c.model_copy(update={'filter_equipment':True})
    port.current={'state':'filtered','before':97}
    port.u.wait=Mock()
    port.u.click=Mock()
    order=Mock()
    port.select_saved=order.select_saved
    port.reconcile_returned=order.reconcile_returned
    port.return_to_challenge()
    assert [call[0] for call in order.mock_calls]==['select_saved','reconcile_returned']
    port.u.click.assert_called_once_with('完成',(1560,990,1850,1065))
    port.current['state']='settlement'
    port.u.click.reset_mock()
    with pytest.raises(Attention):
        port.return_to_challenge()
    port.u.click.assert_not_called()


def test_disc_already_discarded_is_not_toggled_and_changed_item_is_not_marked():
    from game_hub.native.disc_reward import DiscRewards
    item=SimpleNamespace(locked=False,discarded=True,model_dump=Mock(return_value={'fingerprint':'original'}))
    session=SimpleNamespace(key=Mock())
    rewards=DiscRewards(SimpleNamespace(u=SimpleNamespace(),s=session))
    rewards.detail=Mock(return_value=True)
    rewards.last_item=item
    rewards.read_item=Mock(return_value=item)
    rewards.mark('discard')
    session.key.assert_not_called()
    changed=SimpleNamespace(model_dump=Mock(return_value={'fingerprint':'changed'}))
    rewards.read_item.return_value=changed
    with pytest.raises(Attention,match='发生变化'):
        rewards.mark('discard')
    session.key.assert_not_called()


def test_disc_verify_requires_two_stable_matching_positive_mark_reads():
    from game_hub.native.disc_reward import DiscRewards
    session=SimpleNamespace(sleep=Mock())
    rewards=DiscRewards(SimpleNamespace(u=SimpleNamespace(),s=session))
    rewards.capture=Mock()
    marked=SimpleNamespace(fingerprint='original',discarded=True)
    changed=SimpleNamespace(fingerprint='changed',discarded=True)
    rewards.read_item=Mock(side_effect=[marked,changed])
    assert not rewards.verify('original','discard')
    rewards.capture.assert_not_called()
    rewards.read_item=Mock(return_value=marked)
    assert rewards.verify('original','discard')
    assert rewards.read_item.call_count==2


def _again_port(tmp_path,*,state='filtered',power='140/60',score=.99):
    from game_hub.native.zzz_power import stage_catalog as zzz_catalog
    stage=next(s['value'] for s in zzz_catalog()['stages'] if s['category']=='驱动盘')
    config=NativeConfig(game='zzz',stage=stage,filter_equipment=True,zzz_hold_attack_confirmed=True)
    session=SimpleNamespace(directory=tmp_path,evidence=Mock(),sleep=Mock(),release_left=Mock(),check=Mock())
    ui=SimpleNamespace(s=session,log=Mock(),click=Mock(),wait=Mock(),
                       targets=Mock(side_effect=lambda pattern,rect:[Word(power,(1100,1010,90,30),score)] if pattern.startswith(r'\d') else []))
    port=DiscPort(ui,config)
    port.current={'before':200,'cost':60,'state':state,'attacks':1,'restarts':0}
    port.proof['battles'].append(port.current)
    port.fight_started=Mock()
    return port,ui


def test_fight_again_clicks_replay_only_after_filtered_settlement_and_checks_battery(tmp_path):
    port,ui=_again_port(tmp_path)
    port.fight_again()
    ui.click.assert_called_once_with('再来一次',(1200,990,1530,1065))
    assert port.proof['battles'][0]['after']==140 and port.proof['battles'][0]['state']=='returned'
    assert port.current['before']==140 and len(port.proof['battles'])==2
    port.fight_started.assert_called_once()


@pytest.mark.parametrize('kwargs,match',[({'state':'settlement'},'筛选尚未完成'),
                                         ({'power':'100/60'},'消耗不一致'),
                                         ({'power':'140/60','score':.8},'无法唯一确认')])
def test_fight_again_refuses_without_filter_or_with_inconsistent_battery(tmp_path,kwargs,match):
    port,ui=_again_port(tmp_path,**kwargs)
    with pytest.raises(Attention,match=match):
        port.fight_again()
    ui.click.assert_not_called()
    port.fight_started.assert_not_called()


def test_fight_again_never_starts_without_enough_battery(tmp_path):
    port,ui=_again_port(tmp_path,power='50/60')
    port.current['before']=110
    with pytest.raises(Attention,match='电量不足'):
        port.fight_again()
    ui.click.assert_not_called()


class _Grid:
    """Rarity-sorted settlement list: two visible rows of four, scrolled one row per swipe."""
    def __init__(self,gold,rows,empty,bounce=0):
        self.gold,self.rows,self.empty,self.offset,self.swipes=gold,rows,empty,0,[]
        # Frames still moving after each swipe; while moving the last visible gold strip is missed.
        self.bounce,self.moving,self.frame=bounce,0,0
    def swipe(self,start,end,duration):
        self.swipes.append((start,end))
        self.offset=max(0,min(self.rows-2,self.offset+(1 if end[1]<start[1] else -1)))
        self.moving=self.bounce+1
    def read(self):
        self.moving=max(0,self.moving-1)
        self.frame+=1
    def gold_rewards(self):
        cards=[Word('S驱动盘',(1359+124*(i%4)+(1 if i%4==2 else 0),479+160*(i//4-self.offset),50,40),1)
               for i in range(self.gold) if self.offset<=i//4<self.offset+2]
        return cards[:-1] if self.moving else cards
    def targets(self,pattern,rect=None):
        if pattern!='EMPTY' or self.offset!=self.rows-2:
            return []
        return [Word('EMPTY',(x-28,722,56,22),.99) for x in (1508,1633,1758)[3-self.empty:]]
    @property
    def image(self):
        import numpy as np
        return np.full((1080,1920,3),40*self.offset+(10*(self.frame%2) if self.moving else 0),dtype=np.uint8)


def _grid_rewards(grid):
    from game_hub.native.disc_reward import DiscRewards
    class S(SimpleNamespace):
        image=property(lambda self:grid.image)
    s=S(swipe=grid.swipe,evidence=Mock(),key=Mock(),click=Mock(),sleep=Mock())
    u=SimpleNamespace(read=grid.read,words=[],targets=grid.targets)
    port=SimpleNamespace(u=u,s=s,settlement=lambda:True,gold_rewards=grid.gold_rewards)
    rewards=DiscRewards(port,batch_number=0)
    rewards.detail=lambda:False
    rewards.arrow=lambda direction:grid.offset>0 if direction=='up' else grid.offset<grid.rows-2
    return rewards,s


@pytest.mark.parametrize('gold,rows,empty',[(1,3,1),(3,3,1),(5,3,1),(5,4,2),(7,5,3),(4,4,2),(5,3,0),(6,4,0)])
def test_settlement_s_discs_in_the_first_two_rows_are_all_enumerated(gold,rows,empty):
    grid=_Grid(gold,rows,empty)
    rewards,s=_grid_rewards(grid)
    assert rewards.item_ids()==list(range(gold))
    assert rewards.boundary and grid.offset==0
    assert [card.box[1] for card in rewards.cards]==[479+160*(i//4) for i in range(gold)]
    s.click.assert_not_called();s.key.assert_not_called()


@pytest.mark.parametrize('bounce',[1,3])
def test_enumeration_reads_the_settlement_only_after_the_list_stops(bounce):
    # Live 2026-11-05: the frame right after swiping back up was 4 px off and the fifth S disc was missed.
    grid=_Grid(5,3,1,bounce=bounce)
    rewards,s=_grid_rewards(grid)
    assert rewards.item_ids()==list(range(5))
    assert grid.offset==0 and not grid.moving


def test_enumeration_stops_when_the_list_never_settles():
    grid=_Grid(5,3,1,bounce=100)
    rewards,s=_grid_rewards(grid)
    with pytest.raises(Attention,match='未停稳'):
        rewards.item_ids()
    s.click.assert_not_called();s.key.assert_not_called()


@pytest.mark.parametrize('gold,rows,empty,message',[
    (8,4,1,'前两行'),(0,3,1,'前两行'),(5,7,1,'末行边界')])
def test_settlement_enumeration_stops_on_hidden_or_unbounded_s_discs(gold,rows,empty,message):
    rewards,s=_grid_rewards(_Grid(gold,rows,empty))
    with pytest.raises(Attention,match=message):
        rewards.item_ids()
    s.click.assert_not_called();s.key.assert_not_called()


def test_s_disc_below_the_second_row_run_stops_enumeration():
    grid=_Grid(5,4,1)
    rewards,_=_grid_rewards(grid)
    visible=grid.gold_rewards
    rewards.p.gold_rewards=lambda:visible()+([Word('S驱动盘',(1359,639,50,40),1)] if grid.offset==2 else [])
    with pytest.raises(Attention,match='结算底部仍有S盘'):
        rewards.item_ids()


def test_full_last_row_needs_an_unchanged_grid_after_one_more_swipe():
    grid=_Grid(5,5,0)
    rewards,s=_grid_rewards(grid)
    # The down arrow is missed one row early: the extra swipe still moves the list.
    rewards.arrow=lambda direction:grid.offset>0 if direction=='up' else grid.offset<grid.rows-3
    with pytest.raises(Attention,match='末行已满'):
        rewards.item_ids()
    s.click.assert_not_called();s.key.assert_not_called()


def _sweep_port(words):
    from game_hub.native.zzz_disc import DiscPort
    from game_hub.native.ui import UI
    port=DiscPort.__new__(DiscPort)
    port.s=SimpleNamespace(click=Mock(),key=Mock(),sleep=Mock(),evidence=Mock(),directory=None)
    port.u=UI(port.s,'zzz',Mock())
    port.u.read=Mock(); port.u.wait=Mock(); port.u.click=Mock()
    port.u.words=words
    port.navigate=Mock(); port.read_battery=Mock(); port.entry=Mock(return_value=True)
    port.proof={'battles':[]}; port.save=Mock()
    return port


_ENTRY_BUTTON=Word('自动战斗',(1184,1006,114,42),.9999)
_DIALOG=[Word('选择使用次数',(640,307,180,34),1),Word('以太电池×213',(792,434,204,28),.999),
         Word('消耗数量×1',(892,597,120,28),1),Word('前往合成',(762,738,112,34),1),
         Word('自动战斗',(1048,736,110,36),1),_ENTRY_BUTTON]


def test_sweep_probe_only_opens_captures_and_closes_the_auto_battle_dialog():
    port=_sweep_port(_DIALOG)
    assert '未确认扫荡' in port.sweep_probe()
    port.navigate.assert_called_once_with(open_team=False)
    port.s.click.assert_called_once_with(_ENTRY_BUTTON)        # the only click: the entry page's button
    port.u.click.assert_not_called()
    port.s.key.assert_called_once_with(0x1B)
    port.entry=Mock(side_effect=[True,False,False,False])      # the dialog never closes back to the entry
    with pytest.raises(Attention,match='Esc 三次'):
        port.sweep_probe()
    port.s.click.reset_mock()
    port.entry=Mock(return_value=False)                         # not on the entry page: nothing is clicked
    with pytest.raises(Attention,match='未确认驱动盘入口'):
        port.sweep_probe()
    port.s.click.assert_not_called()


def test_craft_probe_opens_crafting_and_returns_without_crafting():
    port=_sweep_port(_DIALOG)
    assert '未合成' in port.craft_probe()
    assert [c.args[0] for c in port.u.click.call_args_list]==['前往合成']


def test_sweep_detail_probe_needs_the_result_window_and_only_selects():
    port=_sweep_port([Word('获得',(394,204,62,32),1),Word('第1次使用获得：',(408,339,136,22),1)])
    port.sweep_gold=Mock(return_value=[Word('S驱动盘',(535,395,50,50),1)])
    assert '未锁定或弃置' in port.sweep_detail_probe()
    port.s.click.assert_called_once()
    port.u.click.assert_not_called()
    port.u.words=[]
    with pytest.raises(Attention,match='不是自动战斗获得窗口'):
        port.sweep_detail_probe()


def _screens(port,screens):
    """u.read() shows the next screen's words (the last one repeats)."""
    queue=list(screens)
    def read():
        port.u.words=queue.pop(0) if len(queue)>1 else queue[0]
        return port.u.words
    port.u.read=Mock(side_effect=read)
    read()


_ENTRY=[Word('自动拆解',(162,1010,112,36),1),Word('212',(1032,1008,56,36),1),_ENTRY_BUTTON,Word('下一步',(1656,1008,84,38),1)]


def _craft_page(batteries,count=1,power='203/60'):
    return [Word('道具处理',(180,33,120,34),1),Word(f'以太电池×{batteries}',(1414,204,208,34),1),
            Word(f'合成数量×{count}',(1472,524,116,21),1),Word(power,(1592,815,68,22),1),
            Word('3',(1732,460,26,26),1),Word('合成',(1662,1008,64,40),1)]


def test_crafting_takes_the_smallest_of_setting_power_and_materials_and_checks_the_count():
    port=_sweep_port([])
    port.u.wait=lambda condition,*a,**k: condition() or (_ for _ in ()).throw(Attention('wait'))
    port.u.click=Mock(side_effect=lambda text,rect: None)
    port.close_to_entry=Mock(); port.open_sweep_dialog=Mock()
    confirm=[Word('确认使用下列素材合成3个[以太电池]吗？',(688,408,500,30),1),Word('确认',(1102,714,60,30),1)]
    popup=[Word('获得',(932,407,58,32),1),Word('以太电池',(924,616,72,20),1),Word('确认',(952,714,52,32),1)]
    # Live 2026-11-05: after crafting the material count was missing from the frame; only the title counts.
    _screens(port,[_craft_page(212),_craft_page(212,3),confirm,popup,_craft_page(215,1,'23/60')])
    port.u.click.side_effect=lambda text,rect: port.u.read() if text in ('合成','确认') else None
    assert port.craft_batteries(5)==3                          # 203 power: three, not five
    assert [c.args[0].text for c in port.s.click.call_args_list]==['+','+']
    assert [c.args[0] for c in port.u.click.call_args_list]==['前往合成','合成','确认']
    assert port.proof['craft']['state']=='crafted' and port.proof['craft']['batteries_after']==215


def test_crafting_stops_when_the_battery_count_does_not_rise():
    port=_sweep_port([])
    port.u.wait=lambda condition,*a,**k: condition() or (_ for _ in ()).throw(Attention('wait'))
    port.close_to_entry=Mock(); port.open_sweep_dialog=Mock()
    confirm=[Word('确认使用下列素材合成1个[以太电池]吗？',(688,408,500,30),1),Word('确认',(1102,714,60,30),1)]
    _screens(port,[_craft_page(212),_craft_page(212),confirm,_craft_page(212)])
    port.u.click=Mock(side_effect=lambda text,rect: port.u.read() if text in ('合成','确认') else None)
    with pytest.raises(Attention,match='已确认合成，但'):
        port.craft_batteries(1)


def test_sweep_spends_exactly_one_battery_and_returns_to_the_entry():
    port=_sweep_port([])
    port.c=SimpleNamespace(filter_equipment=False)
    port.entry=lambda: any(w.text=='下一步' for w in port.u.words)
    port.u.wait=Mock()
    port.close_to_entry=Mock(side_effect=lambda name: port.u.read())
    dialog=[w if not w.text.startswith('以太电池') else Word('以太电池×212',w.box,w.score) for w in _DIALOG]
    after=[w if w.text!='212' else Word('211',w.box,w.score) for w in _ENTRY]
    _screens(port,[_ENTRY,_ENTRY,dialog,after,after])
    port.open_sweep_dialog=Mock(side_effect=lambda navigate=True: port.u.read())
    port.sweep_filtered(1)
    assert port.u.click.call_args.args[0]=='自动战斗'
    assert port.proof['sweeps']==[{'index':1,'batteries_before':212,'state':'returned','batteries_after':211}]


def test_too_few_batteries_skip_the_sweep_for_ordinary_fighting():
    port=_sweep_port(_ENTRY)
    port.c=SimpleNamespace(zzz_craft_batteries=False,zzz_battery_sweep=True,zzz_sweep_count=300)
    port.entry=Mock(return_value=True)
    port.sweep_filtered=Mock()
    assert port.battery_phase()==(0,0)
    port.sweep_filtered.assert_not_called()


def test_sweep_window_enumeration_and_captions_on_the_live_frame():
    import json
    import cv2
    import numpy as np
    from game_hub.native.sweep_reward import SweepRewards
    run=Path(__file__).resolve().parents[1]/'data'/'native-runs'/'38aacc8daf3c4849b4c3cfae1d6625c9'
    if not (run/'zzz-sweep-detail-selected.png').is_file():
        pytest.skip('live evidence not present')
    port=_sweep_port([Word(w['text'],tuple(w['box']),w['score']) for w in
                      json.loads((run/'zzz-sweep-detail-selected.json').read_text(encoding='utf-8'))])
    port.s.image=cv2.imdecode(np.fromfile(str(run/'zzz-sweep-detail-selected.png'),np.uint8),1)
    rewards=SweepRewards(port,1)
    assert rewards.item_ids()==[0,1,2]
    assert rewards.cards==[(560,420),(667,420),(774,420)]
    assert rewards.selected((560,420)) and not rewards.selected((667,420))
    assert rewards.detail() and rewards.caption_state('lock') is False and rewards.caption_state('discard') is False


@pytest.mark.parametrize('run,frame,subs',[('6bef9089a7154e39b09f6d3b8cac1355','zzz-sweep-item-2-sweep-01',4),
                                           ('6bef9089a7154e39b09f6d3b8cac1355','zzz-sweep-item-0-sweep-01',3),
                                           ('38aacc8daf3c4849b4c3cfae1d6625c9','zzz-sweep-detail-selected',3)])
def test_sweep_detail_panel_reads_three_or_four_substats(run,frame,subs):
    # Live 2026-11-05: the scroll arrow under a fourth substat row read as 'V' and spoiled that row.
    import json
    from game_hub.native.disc_reader import SWEEP_LAYOUT, parse_disc
    path=Path(__file__).resolve().parents[1]/'data'/'native-runs'/run/(frame+'.json')
    if not path.is_file():
        pytest.skip('live evidence not present')
    words=[Word(w['text'],tuple(w['box']),w['score']) for w in json.loads(path.read_text(encoding='utf-8'))]
    item=parse_disc(words,locked=False,discarded=False,states_reliable=True,layout=SWEEP_LAYOUT)
    assert item.complete and len(item.subs)==subs and item.all_substats_revealed==(subs==4)
