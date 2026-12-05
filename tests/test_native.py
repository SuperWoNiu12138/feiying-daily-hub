from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from game_hub.app import create_app
from game_hub.native.adapter import NativeAdapter
from game_hub.native.config import NativeCatalog, NativeConfig
from game_hub.native.engine import Engine
from game_hub.native.rules import Equipment, KeepRule, decide
from game_hub.native.session import Attention, Cancelled, Word, find
from game_hub.native.settlement import process_settlement
from game_hub.service import Hub
from game_hub.store import Store
from game_hub.worker import execute_one


def equipment(**kwargs):
    return Equipment(fingerprint='item-1', set_name='套装甲', slot='躯干', main='暴击率',
                     subs={'暴击率': 3.2, '攻击力%': 4.3}, complete=True, confidence=.99,
                     all_substats_revealed=True, **kwargs)


def test_rule_and_conditions_and_or_between_rules():
    rules = [KeepRule(name='双暴', required=['暴击率','暴击伤害']),
             KeepRule(name='攻击套', sets=['套装甲'], mains=['暴击率'], any_of=['攻击力%','速度'], minimum_matches=1)]
    assert decide(equipment(), rules).reason == '命中保留规则：攻击套'
    assert decide(equipment(), rules[:1]).action == 'review'


@pytest.mark.parametrize('change', [{'complete':False}, {'confidence':.8}, {'fingerprint':''}, {'set_name':''}])
def test_uncertain_equipment_never_discarded(change):
    item=equipment().model_copy(update=change)
    assert decide(item,[KeepRule(name='速度',required=['速度'])]).action == 'review'


def test_partial_and_existing_statuses_are_protected():
    rule = KeepRule(name='速度',required=['速度'])
    assert decide(equipment(locked=True),[rule]).action == 'unchanged'
    assert decide(equipment(equipped=True),[rule]).action == 'unchanged'
    partial=equipment().model_copy(update={'all_substats_revealed':False})
    assert decide(partial,[rule]).action == 'review'
    assert decide(partial,[rule],True).action == 'review'
    assert decide(partial,[rule],True,game='zzz').action == 'discard'
    assert decide(equipment(),[]).action == 'review'
    assert decide(equipment(discarded=True),[KeepRule(name='攻击',required=['攻击力%'])]).action == 'review'


def test_rule_value_threshold_and_invalid_rules():
    assert decide(equipment(),[KeepRule(name='速度',minimum_values={'速度':2})]).action=='discard'
    assert decide(equipment(),[KeepRule(name='攻击',minimum_values={'攻击力%':4})]).action=='lock'
    for fields in [{}, {'any_of':['速度'],'minimum_matches':2}, {'any_of':['速度']}, {'required':['随机']}, {'minimum_values':{'速度':float('nan')}}]:
        with pytest.raises(ValidationError): KeepRule(name='无效',**fields)


class Settlement:
    def __init__(self): self.item=equipment(); self.marks=[]; self.complete=True; self.changed=False
    def assert_settlement(self): pass
    def item_ids(self): return ['slot-1']
    def open_item(self,item_id): pass
    def read_item(self):
        result=self.item.model_copy(deep=True)
        if self.changed: result.fingerprint='other-item'
        self.changed=getattr(self,'change_next',False)
        return result
    def mark(self,action): self.marks.append(action)
    def verify(self,fingerprint,action): return getattr(self,'verified',True)
    def close_item(self): pass
    def enumeration_complete(self): return self.complete


def test_settlement_marks_and_verifies_before_continuing():
    port=Settlement()
    results=process_settlement(port,[KeepRule(name='攻击',required=['攻击力%'])],False,lambda _:None,lambda:False)
    assert results[0]['action']=='lock' and port.marks==['lock']
    port=Settlement(); port.change_next=True
    with pytest.raises(Attention,match='发生变化'):
        process_settlement(port,[KeepRule(name='攻击',required=['攻击力%'])],False,lambda _:None,lambda:False)
    assert port.marks==[]
    port=Settlement(); port.verified=False
    with pytest.raises(Attention,match='标记已经生效'):
        process_settlement(port,[KeepRule(name='攻击',required=['攻击力%'])],False,lambda _:None,lambda:False)


def test_settlement_incomplete_or_cancelled_never_continues():
    port=Settlement(); port.complete=False
    with pytest.raises(Attention,match='全部掉落'):
        process_settlement(port,[],False,lambda _:None,lambda:False)
    with pytest.raises(Cancelled):
        process_settlement(Settlement(),[],False,lambda _:None,lambda:True)


def test_reviewed_equipment_stays_untouched_and_blocks_batch_success():
    port=Settlement()
    port.item=port.item.model_copy(update={'complete':False})
    messages=[]
    with pytest.raises(Attention,match='1 件装备仍待核对'):
        process_settlement(port,[KeepRule(name='攻击',required=['攻击力%'])],True,messages.append,lambda:False)
    assert not port.marks and any('review' in message for message in messages)
    # Existing positive locks remain a verified preserved state, not a review.
    port=Settlement();port.item=port.item.model_copy(update={'locked':True})
    result=process_settlement(port,[],False,lambda _:None,lambda:False)
    assert result[0]['action']=='unchanged' and not port.marks


@pytest.fixture
def native(tmp_path):
    store=Store(tmp_path/'data')
    store.set_setting('maaend_path',str(tmp_path/'absent'))
    store.set_setting('starrail_path',str(tmp_path/'absent'))
    store.set_setting('zzz_path',str(tmp_path/'absent'))
    exe=tmp_path/'Game.exe'; exe.write_bytes(b'isolated fixture')
    config=NativeConfig(game='starrail',game_path=str(exe),window_title='Fixture game',tasks=['email'])
    return store,config


def test_native_rest_save_queue_and_config_change_guard(native):
    store,config=native
    with TestClient(create_app(store.directory,start_worker=False)) as client:
        assert client.get('/api/native/starrail').json()['config']['tasks']==[]
        saved=client.put('/api/native/starrail',json=config.model_dump()).json()
        assert saved['engine']=='native'
        assert client.get('/api/games').json()[1]['adapter']=='自研任务执行器'
        result=client.post('/api/runs',json={'profile_id':saved['id'],'request_key':'native'}).json()
        assert store.run(result['run']['id'],internal=True)['snapshot']['engine']=='native'
        assert client.put('/api/native/starrail',json=config.model_dump()).status_code==400
        client.post(f"/api/runs/{result['run']['id']}/cancel")
        config.name='已修改'
        assert client.put('/api/native/zzz',json=config.model_dump()).status_code==400
        store.set_setting('native_starrail',config.model_dump())
        assert client.post('/api/runs',json={'profile_id':saved['id']}).status_code==400


def test_rule_preview_is_readonly(native):
    store,config=native
    with TestClient(create_app(store.directory,start_worker=False)) as client:
        response=client.post('/api/native/rules/preview',json={'equipment':equipment().model_dump(),'rules':[KeepRule(name='攻击',required=['攻击力%']).model_dump()]})
        assert response.json()['action']=='lock'
        assert store.profiles()==[] and store.runs()==[]


def test_battle_requires_explicit_plan_and_filter_rules():
    with pytest.raises(ValidationError): NativeConfig(game='starrail',tasks=['power'])
    with pytest.raises(ValidationError): NativeConfig(game='starrail',tasks=['power'],stage='关卡甲',auto_battle_confirmed=True)
    with pytest.raises(ValidationError): NativeConfig(game='zzz',tasks=['power'])
    with pytest.raises(ValidationError): NativeConfig(game='zzz',tasks=['coffee'],coffee='饮品')


def test_native_executor_uses_same_queue_and_records_evidence(native,monkeypatch):
    store,config=native
    profile=NativeCatalog(store,'starrail').save(config)
    Hub(store).submit(profile['id'],'fixture')
    run=store.claim()
    closed=[]
    session=SimpleNamespace(focus=lambda:None,check=lambda:None,close=lambda:closed.append(True),evidence=lambda:None)
    engine=SimpleNamespace(execute=lambda task:'明确的已领取标记')
    monkeypatch.setattr('game_hub.native.adapter.desktop_ready',lambda:(True,''))
    execute_one(store,NativeAdapter(store,lambda *a:session,lambda *a:engine),run,lambda:False)
    assert store.run(run['id'])['status']=='succeeded'
    assert store.run(run['id'])['items'][0]['status']=='succeeded' and closed


class FakeSession:
    def __init__(self,screens): self.screens=screens; self.index=0; self.clicks=[]
    def read(self): return [Word(text,(1000,500,100,40)) for text in self.screens[self.index]]
    def click(self,word): self.clicks.append(word.text); self.index=min(self.index+1,len(self.screens)-1)
    def sleep(self,_): pass


def test_claim_requires_after_action_evidence():
    config=NativeConfig(game='starrail')
    session=FakeSession([['邮件','全部领取'],['邮件','已领取']])
    assert '已确认' in Engine(session,config,lambda _:None).execute('email')
    assert session.clicks==['全部领取']
    session=FakeSession([['邮件','不明文字']])
    with pytest.raises(Attention): Engine(session,config,lambda _:None).execute('email')
    assert session.clicks==[]


def test_uncalibrated_battle_does_not_send_inputs():
    config=NativeConfig(game='starrail',stage='关卡甲',auto_battle_confirmed=True,rules=[KeepRule(name='速度',required=['速度'])])
    session=FakeSession([['关卡甲','挑战']])
    with pytest.raises(Attention,match='未消耗体力'): Engine(session,config,lambda _:None).power()
    assert session.clicks==[]


def test_duplicate_ocr_targets_are_not_clicked():
    with pytest.raises(Attention): find([Word('领取',(0,0,30,20)),Word('领取',(100,0,30,20))],'领取')
