from dataclasses import replace

import pytest

from game_hub.native.config import NativeConfig
from game_hub.native.engine import Engine
from game_hub.native.power import PowerState, affordable, begin_batch
from game_hub.native.session import Attention, Cancelled, Word


class Port:
    def __init__(self, available=95, cost=40, maximum=8, outcomes=None):
        self.state=PowerState('Fixture',available,cost,1,maximum)
        self.actions=[]
        self.outcomes=iter(outcomes or ['started'])
    def read(self):return self.state
    def select_count(self,count):
        self.actions.append(('select',count));self.state=replace(self.state,selected=count)
    def try_start(self):
        result=next(self.outcomes);self.actions.append(('start',self.state.selected))
        if result=='refill':self.state=replace(self.state,refill_prompt=True)
        return result
    def cancel_refill(self):
        self.actions.append(('cancel_refill',));self.state=replace(self.state,refill_prompt=False)


def test_choose_affordable_maximum_and_obey_game_batch_cap():
    p=Port()
    assert begin_batch(p,'Fixture',lambda:False,lambda _:None)==2
    assert p.actions==[('select',2),('start',2)]
    p=Port(available=240,cost=10,maximum=6)
    assert begin_batch(p,'Fixture',lambda:False,lambda _:None)==6
    p=Port(available=39)
    assert begin_batch(p,'Fixture',lambda:False,lambda _:None)==0 and not p.actions
    assert affordable(PowerState('Fixture',0,40,0,0),'Fixture')==0


def test_refill_cancel_verify_and_minus_one_until_started_or_zero():
    p=Port(available=240,outcomes=['refill','refill','started'])
    assert begin_batch(p,'Fixture',lambda:False,lambda _:None)==4
    assert p.actions==[('select',6),('start',6),('cancel_refill',),('select',5),('start',5),('cancel_refill',),('select',4),('start',4)]
    p=Port(available=40,outcomes=['refill'])
    assert begin_batch(p,'Fixture',lambda:False,lambda _:None)==0
    assert p.actions==[('select',1),('start',1),('cancel_refill',)]


def test_unverified_counts_prompt_and_stale_stage_never_start():
    p=Port()
    p.select_count=lambda n:p.actions.append(('unverified',n))
    with pytest.raises(Attention,match='未确认生效'):begin_batch(p,'Fixture',lambda:False,lambda _:None)
    assert not any(a[0]=='start' for a in p.actions)
    p=Port(available=240,outcomes=['refill'])
    p.cancel_refill=lambda:p.actions.append(('failed_cancel',))
    with pytest.raises(Attention):begin_batch(p,'Fixture',lambda:False,lambda _:None)
    assert sum(a[0]=='start' for a in p.actions)==1
    p=Port()
    p.state=replace(p.state,stage='Wrong')
    with pytest.raises(Attention):begin_batch(p,'Fixture',lambda:False,lambda _:None)
    assert p.actions==[]


@pytest.mark.parametrize('change',[{'reliable':False},{'cost':0},{'available':-1},{'available':True},{'selected':9},{'maximum':0}])
def test_unreliable_power_state_is_rejected(change):
    with pytest.raises(Attention):affordable(replace(PowerState('Fixture',95,40,1,8),**change),'Fixture')


def test_cancellation_never_retries_after_dismissing_refill():
    p=Port(available=40,outcomes=['refill'])
    stopping=lambda:any(a[0]=='start' for a in p.actions)
    with pytest.raises(Cancelled):begin_batch(p,'Fixture',stopping,lambda _:None)
    assert p.actions[-1]==('cancel_refill',)


def test_new_defaults_are_auto_existing_positive_rounds_remain_fixed():
    assert NativeConfig(game='starrail').rounds==0
    old=NativeConfig(game='starrail',rounds=3)
    assert NativeConfig.model_validate(old.model_dump()).rounds==3
    config=NativeConfig(game='starrail',stage='Fixture',filter_equipment=False)
    with pytest.raises(Attention,match='批量次数'):
        Engine(object(),config,lambda _:None).power()


def test_each_batch_settlement_is_verified_before_next_challenge():
    events=[]
    class Batch(Port):
        def try_start(self):
            events.append('start');self.state=replace(self.state,available=self.state.available-self.state.selected*self.state.cost)
            return 'started'
        def return_to_challenge(self):events.append('return')
    batch=Batch(available=80,maximum=1)
    class Screen:
        stopping=staticmethod(lambda:False)
        def read(self):return [Word('Fixture',(100,100,200,40)),Word('挑战成功',(100,200,200,40)),Word('再来一次',(100,300,200,40))]
    class Rewards:
        def assert_settlement(self):pass
        def item_ids(self):return []
        def enumeration_complete(self):events.append('settlement_verified');return True
    config=NativeConfig(game='starrail',stage='Fixture')
    result=Engine(Screen(),config,lambda _:None,lambda _:Rewards(),lambda *_:batch).power()
    assert '完成 2 次' in result
    assert events==['start','settlement_verified','return','start','settlement_verified']
    batch=Batch(available=80,maximum=1);events.clear()
    class Incomplete(Rewards):
        def enumeration_complete(self):return False
    with pytest.raises(Attention,match='全部掉落'):
        Engine(Screen(),config,lambda _:None,lambda _:Incomplete(),lambda *_:batch).power()
    assert events==['start']


def test_batch_limit_caps_the_original_power_budget():
    p=Port(available=240,cost=40)
    assert begin_batch(p,'Fixture',lambda:False,lambda _:None,limit=2)==2
    assert p.actions==[('select',2),('start',2)]
