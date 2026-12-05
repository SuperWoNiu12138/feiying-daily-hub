import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from game_hub.app import create_app
from game_hub.native import equipment_assist as assist
from game_hub.native.config import NativeCatalog, NativeConfig
from game_hub.native.rules import Equipment, KeepRule
from game_hub.native.session import Attention, Word
from game_hub.store import Store


def setup(store, tmp_path, game):
    exe = tmp_path/f'{game}.exe'; exe.write_bytes(b'fixture')
    config = NativeConfig(game=game, game_path=str(exe), window_title='Fixture', tasks=['email'],
                          rules=[KeepRule(name='keep', required=['暴击率'])], allow_partial_discard=True)
    NativeCatalog(store, game).save(config)
    return config


class FakeSession:
    def __init__(self, config, folder, stopping):
        self.directory = folder; folder.mkdir(parents=True, exist_ok=True)
        self.stopping = stopping; self.closed = False; self.armed = False; self.image = None

    def check(self):
        if self.stopping():
            raise Attention('preempted')

    def read(self):
        self.check(); return []

    def evidence(self, name):
        pass

    def arm(self):
        self.check(); self.armed = True

    def close(self):
        self.closed = True


class FakePort:
    def __init__(self, session):
        self.s = session; self.current = None; self.marked = []; self.visited = set()
        # Identical equipment stats must still process two distinct positions.
        self.items = [Equipment(fingerprint='identical',set_name='fixture',slot='1',main='生命值',
            subs={'暴击率':3},complete=True,confidence=.99,all_substats_revealed=True) for _ in range(2)]

    def assert_settlement(self):
        self.s.check()

    def item_ids(self):
        return [0,1]

    def open_item(self, index):
        self.current = index

    def read_item(self):
        self.s.check(); return self.items[self.current].model_copy(deep=True)

    def mark(self, action):
        assert self.s.armed
        self.s.check(); self.marked.append((self.current,action))
        self.items[self.current].locked = action == 'lock'
        self.items[self.current].discarded = action == 'discard'

    def verify(self, fingerprint, action):
        self.s.check(); return True

    def close_item(self):
        self.visited.add(self.current)

    def enumeration_complete(self):
        return self.visited == {0,1}


@pytest.mark.parametrize('game',assist.GAMES)
def test_observer_stable_trigger_latch_known_exit_new_batch_and_restart(tmp_path,game):
    store=Store(tmp_path/'data');setup(store,tmp_path,game)
    sessions=[];ports=[];kind=['settlement']
    def factory(*args):
        s=FakeSession(*args);sessions.append(s);return s
    def port(s,g):
        p=FakePort(s);ports.append(p);return p
    observer=assist.Observer(store,lambda:False,session_factory=factory,
        window_finder=lambda *_:([(SimpleNamespace(hwnd=10),99)],False),foreground_fn=lambda:10,
        classify=lambda *_:kind[0],port_factory=port,external_busy=lambda:False)
    assert not assist.assist_status(store,game)['enabled']
    assist.set_assist(store,game,True)
    observer.tick();assert not ports
    observer.tick();assert ports[0].marked==[(0,'lock'),(1,'lock')]
    assert assist.assist_status(store,game)['counts']['lock']==2
    for _ in range(3):observer.tick()
    assert len(ports)==1
    kind[0]='unknown'
    observer.tick();observer.tick();kind[0]='settlement'
    observer.tick();observer.tick();assert len(ports)==1
    assist.set_assist(store,game,False);assist.set_assist(store,game,True)
    observer.tick();observer.tick();assert len(ports)==1
    kind[0]='away';observer.tick();observer.tick()
    kind[0]='settlement';observer.tick();observer.tick();assert len(ports)==2
    observer.reset();assert not assist.assist_status(store,game)['enabled']
    observer.close()
    assert store.setting('assist_latch_'+game)  # restart never forgets claimed batch
    observer.close()
    assert all(s.closed for s in sessions)
    result=list((store.directory/'equipment-assist'/game).glob('*/result.json'))
    assert len(result)==2 and json.loads(result[0].read_text(encoding='utf-8'))['results']


@pytest.mark.parametrize('problem',['background','ambiguous','external','hold','cancel','changed','failure'])
def test_no_input_on_conflicts_and_failure_requires_explicit_resume(tmp_path,problem):
    store=Store(tmp_path/'data');config=setup(store,tmp_path,'zzz');assist.set_assist(store,'zzz',True)
    sessions=[];ports=[]
    def factory(*args):
        s=FakeSession(*args);sessions.append(s);return s
    def port(s,g):
        p=FakePort(s);ports.append(p)
        if problem=='cancel':assist.set_assist(store,'zzz',False)
        if problem=='changed':
            values=store.setting('native_zzz');values['name']='changed';store.set_setting('native_zzz',values)
        if problem=='failure':p.verify=lambda *_:False
        return p
    observer=assist.Observer(store,lambda:False,session_factory=factory,
        window_finder=lambda *_: ([(SimpleNamespace(hwnd=10),99)]*(2 if problem=='ambiguous' else 1),False),
        foreground_fn=lambda:11 if problem=='background' else 10,classify=lambda *_:'settlement',
        port_factory=port,external_busy=lambda:problem=='external')
    if problem=='hold':store.set_setting('queue_hold','held')
    observer.tick();observer.tick()
    if problem in ('cancel','changed'):
        assert ports and not ports[0].marked
    elif problem=='failure':
        assert ports[0].marked==[(0,'lock')]
        assert not assist.assist_status(store,'zzz')['enabled']
        assert store.setting('assist_latch_zzz')
    else:assert not ports
    observer.close()
    assert all(s.closed for s in sessions)


def test_queued_daily_preempts_observer_before_next_input(tmp_path):
    store=Store(tmp_path/'data');config=setup(store,tmp_path,'starrail')
    observer=assist.Observer(store,lambda:False,external_busy=lambda:False)
    assert not observer.blocked()
    profile=store.profiles()[0]
    store.submit(profile,{'engine':'native','config':config.model_dump()},'fixture')
    assert observer.blocked()


def test_api_opt_in_both_games_and_preserves_saved_config(tmp_path):
    app=create_app(tmp_path/'data',start_worker=False)
    store=Store(tmp_path/'data')
    for game in assist.GAMES:setup(store,tmp_path,game)
    before={g:store.setting('native_'+g) for g in assist.GAMES};profiles=store.profiles()
    with TestClient(app) as client:
        for game in assist.GAMES:
            url=f'/api/native/{game}/equipment-assist'
            assert client.get(url).json()['enabled'] is False
            assert client.put(url,json={'enabled':True}).json()['enabled'] is True
            assert client.put(url,json={'enabled':False}).json()['enabled'] is False
        assert client.put('/api/native/endfield/equipment-assist',json={'enabled':True}).status_code==400
        assert not store.runs()
    assert store.profiles()==profiles
    assert before=={g:store.setting('native_'+g) for g in assist.GAMES}


def test_observer_session_never_focuses_and_refuses_user_interruption(monkeypatch):
    monkeypatch.setattr(assist.Session,'check',lambda *_args,**_kwargs:None)
    monkeypatch.setattr(assist,'foreground',lambda:10)
    monkeypatch.setattr(assist,'input_stamp',lambda:5)
    s=object.__new__(assist.AssistSession)
    s.hwnd=10;s.expected_input=4;s.own_input=False
    with pytest.raises(Attention,match='用户操作'):s.check()
    s.expected_input=5;s.check()
    monkeypatch.setattr(assist,'foreground',lambda:20)
    with pytest.raises(Attention,match='失去前台'):s.check()
    with pytest.raises(Attention,match='不会切换'):s.focus()


def test_zzz_settlement_context_has_no_battle_budget(monkeypatch):
    from game_hub.native.disc_reward import DiscRewards
    context=assist.SettlementContext(SimpleNamespace(s=SimpleNamespace()))
    port=DiscRewards(context,batch_number=0)
    assert port.batch_number==0 and not hasattr(context,'proof')


@pytest.mark.parametrize('game',assist.GAMES)
def test_only_high_confidence_settlement_anchors_trigger(game):
    from game_hub.native.ui import UI
    s=SimpleNamespace(image=None,template=lambda *_args,**_kwargs:[])
    ui=UI(s,game,lambda _:None);ui.world=lambda:False
    anchors = [('挑战成功',(800,200,100,30)),('退出关卡',(500,950,100,30)),('再来一次',(1200,950,100,30))] if game=='starrail' else [
        ('完成',(1650,1010,70,20)),('再来一次',(1300,1010,100,20)),
        ('挑战结果',(800,200,100,30)),('完成区域巡防',(200,680,140,20))]
    ui.words=[Word(text,box,.99) for text,box in anchors]
    assert assist.screen_kind(ui,game)=='settlement'
    original=ui.words
    ui.words=[Word(text,box,.8) for text,box in anchors]
    assert assist.screen_kind(ui,game)=='unknown'
    ui.words=original[:-1]
    assert assist.screen_kind(ui,game)=='unknown'


def test_attach_only_session_never_launches_missing_game(tmp_path,monkeypatch):
    from game_hub.native import session as module
    from game_hub import external_process
    monkeypatch.setattr(module,'game_windows',lambda *_:([],False))
    def forbidden(*_args,**_kwargs):
        raise AssertionError('observer must never launch a game')
    monkeypatch.setattr(external_process,'popen',forbidden)
    config=NativeConfig(game='starrail',game_path=str(tmp_path/'missing.exe'))
    with pytest.raises(Attention,match='唯一的游戏窗口'):
        module.Session(config,tmp_path/'observer',lambda:False,attach_only=True)


@pytest.mark.parametrize('busy,shown', [(lambda: 'MaaEnd', 'MaaEnd 正在运行'),
                                        (lambda: True, '外部工具 正在运行')])
def test_waiting_message_names_the_running_tool(tmp_path, busy, shown):
    store=Store(tmp_path/'data');setup(store,tmp_path,'starrail');assist.set_assist(store,'starrail',True)
    observer=assist.Observer(store,lambda:False,external_busy=busy,window_finder=lambda *_:pytest.fail('must not look for the game'))
    observer.tick()
    assert shown in assist.assist_status(store,'starrail')['message']
    observer.close()
