import copy
import json
from types import SimpleNamespace

import httpx
import pytest

from game_hub import maa_current
from game_hub.maa_current import CurrentMaaAdapter, MxuClient, control_main
from game_hub.store import Conflict


@pytest.fixture
def current(hub, monkeypatch):
    path=hub.catalog.root/'config/mxu-MaaEnd.json'
    data=json.loads(path.read_text());data['lastActiveInstanceId']='daily'
    path.write_text(json.dumps(data))
    class FakeMxu:
        busy_ids=[]
        endpoints=['http://127.0.0.1:12701']
        states_list=[]
        def __init__(self,catalog): self.catalog=catalog
        def __enter__(self): return self
        def __exit__(self,*_): pass
        def find(self): return self.endpoints.pop(0) if len(self.endpoints)>1 else self.endpoints[0]
        def busy(self,_): return self.busy_ids
        def validate_config(self,endpoint,instance_id,fingerprint):
            assert self.catalog.current()['id']==instance_id
            assert self.catalog.fingerprint(instance_id)==fingerprint
        def states(self,_):
            if len(self.states_list)>1:return self.states_list.pop(0)
            return self.states_list[0] if self.states_list else {}
        def get(self,_,route): return {}
    monkeypatch.setattr('game_hub.maa_current.ensure_game',lambda *_:None)
    monkeypatch.setattr('game_hub.maa_current.wait_for_update',lambda *_:False)
    monkeypatch.setattr('game_hub.maa_current.MxuClient',FakeMxu)
    monkeypatch.setattr('game_hub.maa_current.desktop_ready',lambda:(True,''))
    monkeypatch.setattr('game_hub.maa_current.tool_processes',lambda _: [SimpleNamespace(pid=99)])
    return hub,path,FakeMxu


def test_readonly_current_reference_no_platform_save_and_no_options_exposed(current):
    hub,path,_=current;before=path.read_bytes()
    game=hub.games()[0]
    assert game['profiles'][0]['id']=='endfield:current'
    assert game['profiles'][0]['instance_id']=='daily'
    assert 'medicine' not in json.dumps(hub.overview())
    assert hub.store.profiles()==[] and path.read_bytes()==before
    assert hub.catalog.inspect()['current_instance_id']=='daily'


def test_submit_snapshots_current_once_without_changing_maa_and_retry_keeps_original(current):
    hub,path,_=current;before=path.read_bytes()
    first=hub.submit('endfield:current','request')
    assert first['run']['status']=='queued'
    internal=hub.store.run(first['run']['id'],internal=True)
    assert internal['snapshot']['engine']=='maa_current'
    assert internal['snapshot']['instance_id']=='daily'
    assert path.read_bytes()==before
    config=json.loads(before);config['lastActiveInstanceId']='quick';path.write_text(json.dumps(config))
    retry=hub.submit('endfield:current','request')
    assert retry['run']['id']==first['run']['id'] and retry['deduplicated']
    assert len(hub.store.runs())==1
    assert hub.submit('endfield:current','other')['run']['id']==first['run']['id']
    assert hub.submit('endfield:current','other')['deduplicated'] is True


def test_no_guessing_when_maa_has_no_valid_current_selection(current):
    hub,path,_=current
    config=json.loads(path.read_text());config.pop('lastActiveInstanceId');path.write_text(json.dumps(config))
    assert hub.games()[0]['profiles']==[]
    with pytest.raises(ValueError,match='MaaEnd 中选中'):hub.submit('endfield:current','missing')
    assert hub.store.runs()==[]


def test_already_running_external_maa_is_reported_without_start_or_record(current):
    hub,_,fake=current;fake.busy_ids=['other-instance']
    result=hub.submit('endfield:current','busy')
    assert result['already_running'] and result['run'] is None
    assert hub.store.runs()==[] and hub.store.profiles()==[]


def state(status, mapping, running=False):
    return {'daily':{'is_running':running,'task_run_state':{
        'overall_status':status,'statuses':{'reward':'succeeded' if status=='Succeeded' else 'running'},
        'mappings':mapping}}}


def test_existing_idle_maa_uses_its_button_and_requires_new_mapping(current,monkeypatch):
    hub,_,fake=current
    hub.submit('endfield:current','start');run=hub.store.claim()
    old=state('Succeeded',{'10':'reward'})
    fake.states_list=[copy.deepcopy(old),copy.deepcopy(old),state('Succeeded',{'11':'reward'})]
    calls=[]
    monkeypatch.setattr('game_hub.catalog.Catalog.open_gui',lambda _:pytest.fail('must reuse'))
    adapter=CurrentMaaAdapter(hub.store,client_factory=fake,controller=lambda d,r,a,*_:calls.append(a))
    monkeypatch.setattr('game_hub.maa_current.time.sleep',lambda _:None)
    result=adapter.execute(run,lambda:False)
    assert result[0]=='succeeded' and calls==['start']
    assert hub.store.run(run['id'])['items'][0]['status']=='succeeded'


def test_stale_success_cannot_count_as_this_run(current,monkeypatch):
    hub,_,fake=current
    hub.submit('endfield:current','stale');run=hub.store.claim()
    baseline=state('Succeeded',{'10':'reward'})['daily']['task_run_state']
    fake.states_list=[state('Succeeded',{'10':'reward'})]
    clock=[0]
    monkeypatch.setattr('game_hub.maa_current.time',SimpleNamespace(monotonic=lambda:clock[0],sleep=lambda _:clock.__setitem__(0,clock[0]+35)))
    result=CurrentMaaAdapter(hub.store,client_factory=fake).monitor(fake(hub.catalog),'endpoint',run,baseline,lambda:False)
    assert result[0]=='unknown'
    assert hub.store.run(run['id'])['items'][0]['status']=='pending'


def test_selection_change_in_queue_never_clicks(current):
    hub,path,fake=current
    hub.submit('endfield:current','change');run=hub.store.claim()
    config=json.loads(path.read_text());config['lastActiveInstanceId']='quick';path.write_text(json.dumps(config))
    result=CurrentMaaAdapter(hub.store,client_factory=fake,controller=lambda *_:pytest.fail('must not click')).execute(run,lambda:False)
    assert result[0]=='needs_attention'


def test_closed_maa_is_opened_without_autostart_then_uses_own_button(current,monkeypatch):
    hub,_,fake=current
    hub.submit('endfield:current','closed');run=hub.store.claim()
    fake.endpoints=[None,'http://127.0.0.1:12701'];fake.states_list=[{},state('Succeeded',{'11':'reward'})]
    calls=[]
    monkeypatch.setattr('game_hub.maa_current.tool_processes',lambda _:[])
    monkeypatch.setattr('game_hub.maa_current.ensure_game',lambda *_:calls.append('game-ready'))
    monkeypatch.setattr('game_hub.catalog.Catalog.open_gui',lambda _:calls.append('open'))
    monkeypatch.setattr('game_hub.maa_current.time.sleep',lambda _:None)
    adapter=CurrentMaaAdapter(hub.store,client_factory=fake,controller=lambda d,r,a,*_:calls.append(a))
    assert adapter.execute(run,lambda:False)[0]=='succeeded'
    assert calls==['game-ready','open','start']


def test_launch_only_has_separate_scope_and_never_opens_or_starts_maa(current,monkeypatch):
    hub,path,fake=current
    before=path.read_bytes()
    result=hub.submit('endfield:current','launch-only',endfield_launch_only=True)
    assert [i['id'] for i in result['run']['items']]==['launch']
    with pytest.raises(Conflict):hub.submit('endfield:current','launch-only')
    with pytest.raises(Conflict):hub.submit('endfield:current','daily-other')
    run=hub.store.claim()
    calls=[]
    monkeypatch.setattr('game_hub.maa_current.ensure_game',lambda *_:calls.append('game-ready'))
    monkeypatch.setattr('game_hub.catalog.Catalog.open_gui',lambda _:pytest.fail('must not open MaaEnd'))
    adapter=CurrentMaaAdapter(hub.store,client_factory=fake,controller=lambda *_:pytest.fail('must not click MaaEnd'))
    assert adapter.execute(run,lambda:False)[0]=='succeeded'
    assert calls==['game-ready'] and path.read_bytes()==before
    assert hub.store.run(run['id'])['items'][0]['status']=='succeeded'


def test_busy_maa_does_not_launch_game(current,monkeypatch):
    hub,_,fake=current
    hub.submit('endfield:current','queued');run=hub.store.claim()
    fake.busy_ids=['daily']
    monkeypatch.setattr('game_hub.maa_current.ensure_game',lambda *_:pytest.fail('must not touch launcher'))
    assert CurrentMaaAdapter(hub.store,client_factory=fake).execute(run,lambda:False)[0]=='needs_attention'


def test_cancellation_stops_ui_orchestration_and_does_not_close_maa(current):
    hub,_,fake=current
    hub.submit('endfield:current','cancel');run=hub.store.claim()
    fake.states_list=[{}]
    calls=[]
    adapter=CurrentMaaAdapter(hub.store,client_factory=fake,controller=lambda d,r,a,*_:calls.append(a))
    result=adapter.monitor(fake(hub.catalog),'endpoint',run,{},lambda:True)
    assert result[0]=='cancelled' and calls==['stop']
    def fail(*_):raise ValueError('stop failed')
    adapter.controller=fail
    assert adapter.monitor(fake(hub.catalog),'endpoint',run,{},lambda:True)[0]=='unknown'


def hang_clock(monkeypatch):
    clock=[0]
    monkeypatch.setattr('game_hub.maa_current.time',SimpleNamespace(monotonic=lambda:clock[0],sleep=lambda s:clock.__setitem__(0,clock[0]+max(s,1))))
    return clock


def running_state():
    return {'daily':{'is_running':True,'task_run_state':{'overall_status':'Running','statuses':{'reward':'running'}}}}


def test_game_window_hung_past_the_limit_stops_maaend_and_leaves_the_game(current,monkeypatch):
    hub,_,fake=current
    hub.submit('endfield:current','hang');run=hub.store.claim()
    clock=hang_clock(monkeypatch)
    calls=[]
    class Maa(fake):
        def states(self,_):
            return {'daily':{'is_running':False}} if calls else running_state()
    adapter=CurrentMaaAdapter(hub.store,client_factory=Maa,controller=lambda d,r,a,*_:calls.append(a),hang_check=lambda:True)
    status,message=adapter.monitor(Maa(hub.catalog),'endpoint',run,{},lambda:False)
    assert status==maa_current.HUNG and calls==['stop']
    assert '无响应' in message and 'MaaEnd 已停止' in message
    assert maa_current.HUNG_LIMIT<=clock[0]<maa_current.HUNG_LIMIT+30
    logs=[entry['message'] for entry in hub.store.events(run['id'])]
    assert '终末地窗口开始无响应' in logs


class HungMaa:
    """MaaEnd for retry tests: each Start runs until the window hangs or, from `good_from` on, succeeds."""
    def __init__(self,fake,clock,good_from=None):
        self.calls,self.clock,self.good_from=[],clock,good_from
        outer=self
        class Maa(fake):
            def busy(self,_): return []
            def states(self,_):
                if not outer.calls or outer.calls[-1]=='stop':
                    return {'daily':{'is_running':False}}
                if outer.good_from and outer.starts()>=outer.good_from:
                    return state('Succeeded',{str(outer.starts()):'reward'})
                return running_state()
        self.client=Maa
    def starts(self): return self.calls.count('start')
    def controller(self,directory,run,action,*_): self.calls.append(action)
    def hung(self): return not(self.good_from and self.starts()>=self.good_from)


def hang_retry(current,monkeypatch,key,good_from=None,close=None,stopping=lambda:False):
    hub,_,fake=current
    hub.submit('endfield:current',key);run=hub.store.claim()
    clock=hang_clock(monkeypatch)
    maa=HungMaa(fake,clock,good_from)
    closed=[]
    monkeypatch.setattr('game_hub.maa_current.launch_spec',lambda *_:('launcher','D:/game/Endfield.exe','Endfield'))
    monkeypatch.setattr('game_hub.native.accounts.close_game',close or (lambda game:closed.append(game) or True))
    adapter=CurrentMaaAdapter(hub.store,client_factory=maa.client,controller=maa.controller,hang_check=maa.hung)
    return adapter.execute(run,stopping),maa,closed,hub,run


def test_a_hang_closes_the_game_and_starts_the_run_again(current,monkeypatch):
    (status,_),maa,closed,hub,run=hang_retry(current,monkeypatch,'retry-ok',good_from=2)
    assert status=='succeeded'
    assert maa.calls==['start','stop','start'] and closed==['D:/game/Endfield.exe']
    assert hub.store.run(run['id'])['items'][0]['status']=='succeeded'


def test_three_hangs_end_the_run_with_the_game_closed(current,monkeypatch):
    (status,message),maa,closed,*_=hang_retry(current,monkeypatch,'retry-out')
    assert status=='needs_attention' and '3 次' in message and '已关闭' in message
    assert maa.calls==['start','stop']*3 and len(closed)==3


def test_the_retry_waits_before_starting_the_game_again(current,monkeypatch):
    (status,_),maa,_,hub,run=hang_retry(current,monkeypatch,'retry-wait',good_from=2)
    assert status=='succeeded'
    logs=[entry['message'] for entry in hub.store.events(run['id'])]
    assert any(f'{maa_current.HUNG_RESTART_WAIT} 秒后' in line and '2/3' in line for line in logs)


def test_a_game_that_will_not_close_ends_the_retries(current,monkeypatch):
    from game_hub.native.session import Attention
    def refuse(game): raise Attention('游戏没有退出')
    (status,message),maa,*_=hang_retry(current,monkeypatch,'retry-noclose',close=refuse)
    assert status=='needs_attention' and '没能关闭游戏' in message
    assert maa.calls==['start','stop']


def test_stopping_during_the_wait_never_starts_again(current,monkeypatch):
    # Stopped once the first attempt's game has closed: `closed` fills before the wait starts.
    closed=[]
    def close(game):
        closed.append(game)
        return True
    (status,message),maa,*_=hang_retry(current,monkeypatch,'retry-stop',close=close,stopping=lambda:bool(closed))
    assert status=='cancelled' and '已关闭' in message
    assert maa.calls==['start','stop'] and len(closed)==1


def test_the_retry_marks_items_pending_again(current,monkeypatch):
    hub,_,fake=current
    hub.submit('endfield:current','retry-items');run=hub.store.claim()
    clock=hang_clock(monkeypatch)
    seen=[]
    class Maa(fake):
        def busy(self,_): return []
        def states(self,_):
            if not calls or calls[-1]=='stop':
                seen.append(hub.store.run(run['id'])['items'][0]['status'])
                return {'daily':{'is_running':False}}
            if calls.count('start')>=2:
                return state('Succeeded',{'2':'reward'})
            return {'daily':{'is_running':True,'task_run_state':{'overall_status':'Running','statuses':{'reward':'succeeded'}}}}
    calls=[]
    monkeypatch.setattr('game_hub.maa_current.launch_spec',lambda *_:('l','D:/game/Endfield.exe','Endfield'))
    monkeypatch.setattr('game_hub.native.accounts.close_game',lambda game:True)
    adapter=CurrentMaaAdapter(hub.store,client_factory=Maa,controller=lambda d,r,a,*_:calls.append(a),hang_check=lambda:calls.count('start')<2)
    assert adapter.execute(run,lambda:False)[0]=='succeeded'
    assert 'succeeded' in seen and seen[-1]=='pending'


def test_a_window_that_recovers_restarts_the_hang_count(current,monkeypatch):
    # A long loading screen may stop answering for a while: only one unbroken stretch counts.
    hub,_,fake=current
    hub.submit('endfield:current','recover');run=hub.store.claim()
    clock=hang_clock(monkeypatch)
    class Maa(fake):
        def states(self,_):
            return state('Succeeded',{'10':'reward'}) if clock[0]>maa_current.HUNG_LIMIT*2 else running_state()
    calls=[]
    limit=maa_current.HUNG_LIMIT
    adapter=CurrentMaaAdapter(hub.store,client_factory=Maa,controller=lambda d,r,a,*_:calls.append(a),
                              hang_check=lambda:clock[0]%limit<limit-20)
    status,_=adapter.monitor(Maa(hub.catalog),'endpoint',run,{},lambda:False)
    assert status=='succeeded' and calls==[]


def test_a_responding_or_missing_window_never_stops_maaend(current,monkeypatch):
    hub,_,fake=current
    hub.submit('endfield:current','fine');run=hub.store.claim()
    clock=hang_clock(monkeypatch)
    class Maa(fake):
        def states(self,_):
            return state('Succeeded',{'10':'reward'}) if clock[0]>maa_current.HUNG_LIMIT+60 else running_state()
    calls=[]
    def broken():
        raise OSError('window went away')
    for check in (lambda:False,broken):
        clock[0]=0
        adapter=CurrentMaaAdapter(hub.store,client_factory=Maa,controller=lambda d,r,a,*_:calls.append(a),hang_check=check)
        assert adapter.monitor(Maa(hub.catalog),'endpoint',run,{},lambda:False)[0]=='succeeded'
    assert calls==[]


def test_unconfirmed_stop_after_a_hang_is_unknown_and_waits_a_bounded_time(current,monkeypatch):
    hub,_,fake=current
    hub.submit('endfield:current','stuck');run=hub.store.claim()
    clock=hang_clock(monkeypatch)
    class Maa(fake):
        def states(self,_):
            return running_state()
    calls=[]
    adapter=CurrentMaaAdapter(hub.store,client_factory=Maa,controller=lambda d,r,a,*_:calls.append(a),hang_check=lambda:True)
    status,message=adapter.monitor(Maa(hub.catalog),'endpoint',run,{},lambda:False)
    assert status=='unknown' and '无响应' in message and '未关闭' in message and calls==['stop']
    assert clock[0]<maa_current.HUNG_LIMIT+60


def test_unconfirmed_stop_after_a_hang_leaves_the_game_and_never_retries(current,monkeypatch):
    hub,_,fake=current
    hub.submit('endfield:current','stuck-run');run=hub.store.claim()
    hang_clock(monkeypatch)
    calls=[]
    class Maa(fake):
        def busy(self,_): return []
        def states(self,_):
            return running_state() if calls else {}
    monkeypatch.setattr('game_hub.native.accounts.close_game',lambda game:pytest.fail('must leave the game'))
    adapter=CurrentMaaAdapter(hub.store,client_factory=Maa,controller=lambda d,r,a,*_:calls.append(a),hang_check=lambda:True)
    assert adapter.execute(run,lambda:False)[0]=='unknown' and calls==['start','stop']


def test_stopping_wins_over_a_hang(current,monkeypatch):
    hub,_,fake=current
    hub.submit('endfield:current','user-stop');run=hub.store.claim()
    hang_clock(monkeypatch)
    fake.states_list=[{}]
    calls=[]
    adapter=CurrentMaaAdapter(hub.store,client_factory=fake,controller=lambda d,r,a,*_:calls.append(a),hang_check=lambda:True)
    assert adapter.monitor(fake(hub.catalog),'endpoint',run,{},lambda:True)[0]=='cancelled'


def test_game_window_hung_reads_only_the_named_window_of_the_game(current,monkeypatch):
    hub,_,_=current
    monkeypatch.setattr('game_hub.maa_current.launch_spec',lambda *_:('launcher','D:/game/Endfield.exe','Endfield'))
    seen=[]
    def windows(path,title,include_hidden):
        seen.append((path,title,include_hidden))
        return [(SimpleNamespace(hwnd=7),1)],False
    monkeypatch.setattr('game_hub.maa_current.game_windows',windows)
    monkeypatch.setattr('game_hub.maa_current.is_hung_window',lambda hwnd:hwnd==7)
    assert maa_current.game_window_hung(hub.catalog,'daily') is True
    assert seen==[('D:/game/Endfield.exe','Endfield',True)]
    monkeypatch.setattr('game_hub.maa_current.is_hung_window',lambda hwnd:False)
    assert maa_current.game_window_hung(hub.catalog,'daily') is False


def test_live_config_and_endpoint_identity_must_match_selected_snapshot(current):
    hub,path,_=current
    config=json.loads(path.read_text());interface=hub.catalog.load()[1]
    identity={'basePath':str(hub.catalog.root),'interface':interface}
    def handle(request):
        return httpx.Response(200,json=identity if request.url.path.endswith('/interface') else config)
    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        mxu=MxuClient(hub.catalog,client)
        fingerprint=hub.catalog.fingerprint('daily')
        mxu.validate_config('http://127.0.0.1:12701','daily',fingerprint)
        config['instances'][0]['tasks'][0]['optionValues']['medicine']=True
        with pytest.raises(ValueError,match='变化'):mxu.validate_config('http://127.0.0.1:12701','daily',fingerprint)
        identity['basePath']=str(hub.catalog.root.parent)
        with pytest.raises(ValueError,match='身份'):mxu.validate_config('http://127.0.0.1:12701','daily',fingerprint)


def test_find_skips_stale_server_and_rejects_ambiguous_matching_services(current):
    hub,path,_=current
    config=json.loads(path.read_text());interface=hub.catalog.load()[1]
    stale=copy.deepcopy(config);stale['instances'][0]['tasks'][0]['optionValues']['medicine']=True
    both=[False]
    def handle(request):
        port=request.url.port
        if port not in (12701,12702):return httpx.Response(404)
        route=request.url.path
        if route.endswith('/interface'):
            return httpx.Response(200,json={'basePath':str(hub.catalog.root),'interface':interface})
        if route.endswith('/maa/state'):return httpx.Response(200,json={'instances':{}})
        return httpx.Response(200,json=config if port==12702 or both[0] else stale)
    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        mxu=MxuClient(hub.catalog,client)
        assert mxu.find()=='http://127.0.0.1:12702'
        both[0]=True
        with pytest.raises(ValueError,match='多份'):mxu.find()


@pytest.mark.parametrize('origin',['user','shutdown'])
def test_permission_helper_rechecks_cancelled_run_without_opening_maa(current,monkeypatch,origin):
    import sys
    hub,_,_=current
    result=hub.submit('endfield:current','helper');run=hub.store.claim()
    if origin=='user':hub.store.cancel(run['id'])
    else:
        from game_hub.app import cancel_current_maa_on_exit
        cancel_current_maa_on_exit(hub.store)
    assert hub.store.run(run['id'])['status']=='cancelling'
    monkeypatch.setattr(sys,'argv',['helper','--maa-control-button',str(hub.store.directory),run['id'],'start'])
    with pytest.raises(SystemExit) as exc:control_main()
    assert exc.value.code==1


def maa_self_update(current, monkeypatch, change_options=False, add_option=False, endpoints=None, retire=None, add_global=False):
    """MaaEnd opens, updates itself to a new version and restarts before the platform presses Start."""
    hub, path, fake = current
    hub.submit('endfield:current', 'self-update'); run = hub.store.claim()
    fake.endpoints = endpoints or [None, 'http://127.0.0.1:12701']; fake.states_list = [{}, state('Succeeded', {'11': 'reward'})]
    calls = []
    monkeypatch.setattr('game_hub.maa_current.tool_processes', lambda _: [])
    monkeypatch.setattr('game_hub.catalog.Catalog.open_gui', lambda _: calls.append('open'))
    monkeypatch.setattr('game_hub.maa_current.time.sleep', lambda _: None)
    def updated(tail, find, stopping, log, upgraded):
        assert upgraded() is False
        interface = hub.catalog.root / 'interface.json'
        data = json.loads(interface.read_text()); data['version'] = 'v9.9.9'; interface.write_text(json.dumps(data))
        assert upgraded() is True
        if change_options:
            config = json.loads(path.read_text()); config['instances'][0]['note'] = 'migrated'; path.write_text(json.dumps(config))
        if add_option:
            # What MXU did on 2026-10-29 for StashBackpackArea: the new version's option gets its default, and a
            # task that had no options at all gets an empty set.
            config = json.loads(path.read_text()); tasks = config['instances'][0]['tasks']
            tasks[0]['optionValues']['area'] = {'type': 'select', 'caseName': 'None'}
            tasks[1]['optionValues'] = {}
            if add_option == 'and-change':
                tasks[0]['optionValues']['medicine'] = True
            path.write_text(json.dumps(config))
        if add_global:
            config = json.loads(path.read_text()); config.setdefault('globalOptionValues', {})
            config['globalOptionValues'] = {**(config['globalOptionValues'] or {}), 'KeymapMove': {'type': 'input', 'values': {}}}
            path.write_text(json.dumps(config))
        if retire:
            # What MXU did on 2026-11-19 for TrialOfSwordmancyRecoverBeforeBattle: the new version replaced the
            # option with another one, dropped the saved value and gave the new option its default.
            declared = {'area': {}, 'medicine': {}} if retire == 'still-declared' else {'area': {}}
            (hub.catalog.root / 'tasks').mkdir(exist_ok=True)
            if retire != 'unreadable':
                (hub.catalog.root / 'tasks' / 'Daily.json').write_text(json.dumps({'task': [], 'option': declared}))
            data = json.loads(interface.read_text()); data['import'] = ['tasks/Daily.json']
            interface.write_text(json.dumps(data))
            config = json.loads(path.read_text()); values = config['instances'][0]['tasks'][0]['optionValues']
            del values['medicine']; values['area'] = {'type': 'switch', 'value': False}
            path.write_text(json.dumps(config))
        calls.append('updated')
        return True
    monkeypatch.setattr('game_hub.maa_current.wait_for_update', updated)
    adapter = CurrentMaaAdapter(hub.store, client_factory=fake, controller=lambda d, r, a, *_: calls.append(a))
    return hub, run, adapter, calls


def test_maa_that_updated_itself_carries_the_run_over_to_the_new_version(current, monkeypatch):
    hub, run, adapter, calls = maa_self_update(current, monkeypatch)
    before = hub.store.run(run['id'], internal=True)['snapshot']
    assert adapter.execute(run, lambda: False)[0] == 'succeeded'
    assert calls == ['open', 'updated', 'start']
    after = hub.store.run(run['id'], internal=True)['snapshot']
    # The permission helper reads this saved snapshot: it must name the new version before Start.
    assert after['fingerprint'] == hub.catalog.fingerprint('daily') != before['fingerprint']
    assert after['options_fingerprint'] == before['options_fingerprint']


def test_maa_update_that_only_added_new_option_defaults_still_starts(current, monkeypatch):
    hub, run, adapter, calls = maa_self_update(current, monkeypatch, add_option=True)
    assert adapter.execute(run, lambda: False)[0] == 'succeeded'
    assert calls == ['open', 'updated', 'start']
    assert hub.store.run(run['id'], internal=True)['snapshot']['fingerprint'] == hub.catalog.fingerprint('daily')
    messages = [event['message'] for event in hub.store.events(run['id'])]
    assert any('新增选项' in message and 'DailyRewards' in message and 'area' in message for message in messages)


def test_maa_update_that_only_added_a_global_option_still_starts(current, monkeypatch):
    hub, run, adapter, calls = maa_self_update(current, monkeypatch, add_global=True)
    assert adapter.execute(run, lambda: False)[0] == 'succeeded'
    assert calls == ['open', 'updated', 'start']
    assert any('全局选项.KeymapMove' in e['message'] for e in hub.store.events(run['id'], 0, 200))


def test_maa_update_that_changed_a_saved_choice_never_starts(current, monkeypatch):
    hub, run, adapter, calls = maa_self_update(current, monkeypatch, add_option='and-change')
    result = adapter.execute(run, lambda: False)
    assert result[0] == 'needs_attention' and '任务设置有变化' in result[1]
    # It names what changed (not the values), so a diagnostic package shows the cause.
    assert 'DailyRewards.medicine' in result[1] and 'area' not in result[1] and 'True' not in result[1]
    assert 'start' not in calls


def test_maa_update_that_retired_an_option_still_starts_and_names_it(current, monkeypatch):
    hub, run, adapter, calls = maa_self_update(current, monkeypatch, retire='retired')
    assert adapter.execute(run, lambda: False)[0] == 'succeeded'
    assert calls == ['open', 'updated', 'start']
    assert hub.store.run(run['id'], internal=True)['snapshot']['fingerprint'] == hub.catalog.fingerprint('daily')
    events = hub.store.events(run['id'])
    assert any('已删除选项' in event['message'] and 'DailyRewards.medicine' in event['message']
               and event['level'] == 'warning' for event in events)
    assert any('新增选项' in event['message'] and 'DailyRewards.area' in event['message'] for event in events)


@pytest.mark.parametrize('retire', ['still-declared', 'unreadable'])
def test_maa_update_that_dropped_a_choice_it_still_declares_or_cannot_show_never_starts(current, monkeypatch, retire):
    hub, run, adapter, calls = maa_self_update(current, monkeypatch, retire=retire)
    result = adapter.execute(run, lambda: False)
    assert result[0] == 'needs_attention' and 'DailyRewards.medicine（已删除）' in result[1]
    assert 'start' not in calls


def test_changed_settings_names_paths_without_values():
    from game_hub.maa_update import changed_settings
    task = lambda id, name, **extra: {'id': id, 'taskName': name, 'enabled': True, **extra}
    before = {'instance': {'id': 'daily', 'savedDevice': {'windowName': 'Endfield'},
                           'preActions': [{'program': 'C:/secret/Endfield.exe', 'enabled': True}],
                           'tasks': [task('a', 'Visit', optionValues={'Reserve': {'type': 'input', 'values': {'Min': '300'}}}),
                                     task('b', 'Shop'), task('c', 'Gone')]},
              'global': {'Keymap': {'values': {'Combo': 'E'}}}, 'settings': {'webServerPort': 12701}}
    after = copy.deepcopy(before)
    after['instance']['savedDevice']['connectedProgramPath'] = 'C:/secret/Endfield.exe'
    after['instance']['preActions'][0]['program'] = 'D:/other/Endfield.exe'
    after['instance']['tasks'] = [task('b', 'Shop', expanded=True),
                                  task('a', 'Visit', optionValues={'Reserve': {'type': 'input', 'values': {'Min': '500'}}}),
                                  task('d', 'Cook')]
    after['global']['Keymap']['values']['Combo'] = 'Q'
    after['settings']['webServerPort'] = 12702
    found = changed_settings(before, after)
    assert found == ['Gone（任务已移除）', 'Shop.expanded（新增）', 'Visit.Reserve.values.Min', 'Cook（新任务）', '任务顺序',
                     'savedDevice.connectedProgramPath（新增）', 'preActions[0].program',
                     '全局选项.Keymap.values.Combo', 'settings.webServerPort']
    assert not any(value in ' '.join(found) for value in ('secret', '500', '12702', "'Q'"))
    assert changed_settings(before, copy.deepcopy(before)) == []


class LoggingMxu:
    """A MaaEnd whose state and log lines arrive one poll at a time."""
    def __init__(self, polls): self.polls = polls; self.lines = []
    def states(self, _):
        state, lines = self.polls.pop(0) if len(self.polls) > 1 else self.polls[0]
        self.lines += lines
        return state
    def get(self, _, route):
        return {'daily': [{'id': str(index), 'message': line, 'type': 'info'} for index, line in enumerate(self.lines)]}


def two_task_run(current):
    hub, path, _ = current
    config = json.loads(path.read_text())
    config['instances'][0]['tasks'] += [{'id': 'shop', 'taskName': 'Shop', 'enabled': True},
                                        {'id': 'visit', 'taskName': 'Visit', 'enabled': True}]
    path.write_text(json.dumps(config))
    hub.submit('endfield:current', 'manual-stop'); run = hub.store.claim()
    labels = {item['id']: item['label'] for item in run['items']}
    return hub, run, labels


def finished(statuses, overall='Failed'):
    return {'daily': {'is_running': False, 'task_run_state': {'overall_status': overall, 'statuses': statuses,
                                                              'mappings': {'11': 'reward'}}}}


def test_stop_pressed_in_maaend_is_cancelled_not_fifteen_failures(current, monkeypatch):
    # Friend's run 06a6e68d (2026-10-29): one task done, then MaaEnd's own Stop; MaaEnd marks the rest failed.
    hub, run, labels = two_task_run(current)
    monkeypatch.setattr('game_hub.maa_current.time.sleep', lambda _: None)
    lines = ['任务开始: ' + labels['reward'], '任务完成: ' + labels['reward'], '任务开始: 停止任务', '任务完成: 停止任务']
    running = {'daily': {'is_running': True, 'task_run_state': {'overall_status': 'Running', 'statuses': {}}}}
    end = finished({'reward': 'succeeded', 'shop': 'failed', 'visit': 'failed'})
    polls = [(running, lines[:2]), (end, lines[2:])]
    status, message = CurrentMaaAdapter(hub.store).monitor(LoggingMxu(polls), 'endpoint', run, {}, lambda: False)
    assert status == 'cancelled' and '手动停止' in message and '已完成 1 项' in message
    items = {item['id']: item['status'] for item in hub.store.run(run['id'])['items']}
    assert items == {'reward': 'succeeded', 'shop': 'cancelled', 'visit': 'cancelled'}


def test_task_that_failed_before_a_maaend_stop_stays_failed(current, monkeypatch):
    hub, run, labels = two_task_run(current)
    monkeypatch.setattr('game_hub.maa_current.time.sleep', lambda _: None)
    lines = ['任务开始: ' + labels['reward'], '任务失败: ' + labels['reward'], '任务开始: 停止任务']
    end = finished({'reward': 'failed', 'shop': 'failed', 'visit': 'failed'})
    status, message = CurrentMaaAdapter(hub.store).monitor(LoggingMxu([(end, lines)]), 'endpoint', run, {}, lambda: False)
    assert status == 'failed' and labels['reward'] in message and '手动停止' in message
    items = {item['id']: item['status'] for item in hub.store.run(run['id'])['items']}
    assert items == {'reward': 'failed', 'shop': 'cancelled', 'visit': 'cancelled'}


def test_failure_without_a_maaend_stop_is_still_a_failure(current, monkeypatch):
    hub, run, labels = two_task_run(current)
    monkeypatch.setattr('game_hub.maa_current.time.sleep', lambda _: None)
    end = finished({'reward': 'succeeded', 'shop': 'failed', 'visit': 'succeeded'})
    mxu = LoggingMxu([(end, ['任务失败: ' + labels['shop']])])
    assert CurrentMaaAdapter(hub.store).monitor(mxu, 'endpoint', run, {}, lambda: False)[0] == 'failed'
    assert hub.store.run(run['id'])['items'][1]['status'] == 'failed'


def test_maa_update_waits_for_the_restarted_service_instead_of_one_look(current, monkeypatch):
    # 2026-10-29: the restarted MaaEnd answered once, then missed one look while it reconnected and saved its config.
    endpoint = 'http://127.0.0.1:12702'
    hub, run, adapter, calls = maa_self_update(current, monkeypatch, endpoints=[None, endpoint, None, None, endpoint])
    assert adapter.execute(run, lambda: False)[0] == 'succeeded'
    assert calls == ['open', 'updated', 'start']


def test_maa_update_that_changed_the_users_options_never_starts(current, monkeypatch):
    hub, run, adapter, calls = maa_self_update(current, monkeypatch, change_options=True)
    result = adapter.execute(run, lambda: False)
    assert result[0] == 'needs_attention' and '任务设置有变化：note（新增）' in result[1]
    assert 'start' not in calls


def test_options_fingerprint_ignores_only_maa_version():
    from game_hub.catalog import Catalog
    catalog = Catalog(SimpleNamespace(setting=lambda key, default=None: 'D:/MaaEnd'))
    config = {'instances': [{'id': 'daily', 'tasks': ['a']}], 'settings': {}}
    old, new = {'version': 'v1', 'resource': [1]}, {'version': 'v2', 'resource': [2]}
    assert catalog.fingerprint('daily', config, old) != catalog.fingerprint('daily', config, new)
    assert catalog.fingerprint('daily', config, old, options_only=True) == catalog.fingerprint('daily', config, new, options_only=True)
    changed = {'instances': [{'id': 'daily', 'tasks': ['b']}], 'settings': {}}
    assert catalog.fingerprint('daily', config, old, options_only=True) != catalog.fingerprint('daily', changed, old, options_only=True)


class Tail:
    def __init__(self, *chunks): self.chunks = list(chunks)
    def read(self): return self.chunks.pop(0) if self.chunks else ''


def run_wait(tail, find=lambda: None, stopping=lambda: False, upgraded=lambda: False):
    from game_hub.maa_update import wait_for_update
    clock, logs = [0], []
    result = wait_for_update(tail, find, stopping, lambda message, level='info': logs.append(message),
                             upgraded, clock=lambda: clock[0], sleep=lambda seconds: clock.__setitem__(0, clock[0] + seconds))
    return result, clock[0], logs


# Lines as MaaEnd (MXU 2.8.0) wrote them on 2026-10-28 in debug/<date>-N.log and debug/mxu-tauri.log.
CHECKED = '2026-10-28 13:48:29 INFO  [App] 更新检查完成: 最新版本=v2.36.0-beta.4, 有更新=false\n'
FOUND = '2026-10-28 09:16:01 INFO  [App] 更新检查完成: 最新版本=v2.36.0-beta.4, 有更新=true\n'
DOWNLOAD = ('[2026-10-28][09:16:02][INFO][mxu_lib::commands::download] download_file: https://github.com/MaaEnd/'
            'MaaEnd/releases/download/v2.36.0-beta.4/MaaEnd-win-x86_64-v2.36.0-beta.4.zip -> D:/MaaEnd/cache\n')
APPLIED = '[2026-10-28][09:16:18][INFO][mxu_lib::commands::update] apply_full_update success\n'


def test_wait_for_update_returns_at_once_without_an_update():
    assert run_wait(Tail(CHECKED))[:2] == (False, 0)
    # A MaaEnd that never logs its check (offline, old version) holds the run only briefly.
    result, waited, _ = run_wait(Tail())
    assert result is False and waited <= 31


def test_wait_for_update_waits_for_install_and_the_restarted_service():
    restarted = iter([None, None, 'http://127.0.0.1:12701'])
    result, waited, logs = run_wait(Tail(FOUND, DOWNLOAD, '', '', APPLIED), find=lambda: next(restarted))
    assert result is True and any('自动更新' in m for m in logs) and logs[-1] == 'MaaEnd 已更新并重启'
    # The old process keeps serving during the download; only a restart after the install counts.
    assert waited >= 6


@pytest.mark.parametrize('line', [
    '[2026-12-20][08:22:26][INFO][mxu_lib::commands::update] 全量更新成功\n',     # the wording since 2026-12-17
    '[2026-12-20][08:22:26][INFO][mxu_lib::commands::update] 增量更新成功\n'])
def test_wait_for_update_knows_the_new_success_wording(line):
    result, waited, logs = run_wait(Tail(FOUND, DOWNLOAD, '', line), find=lambda: 'http://127.0.0.1:12702')
    assert result is True and waited < 10 and logs[-1] == 'MaaEnd 已更新并重启'


def test_wait_for_update_counts_a_new_version_on_disk_whatever_maaend_logs():
    disk, served = iter([False, False, True]), iter([None, None, 'http://127.0.0.1:12702'])
    result, waited, _ = run_wait(Tail(FOUND, DOWNLOAD, 'some other wording\n'), find=lambda: next(served),
                                 upgraded=lambda: next(disk))
    assert result is True and waited < 10


def test_wait_for_update_gives_up_on_failed_or_missing_downloads_and_stops_when_stuck():
    assert run_wait(Tail(FOUND, '2026-10-28 INFO [App] 更新下载失败\n'))[0] is False
    result, waited, _ = run_wait(Tail(FOUND))  # an update without a download link never starts
    assert result is False and 30 < waited < 40
    with pytest.raises(ValueError, match='20 分钟'):
        run_wait(Tail(FOUND, DOWNLOAD))
    from game_hub.native.session import Cancelled
    with pytest.raises(Cancelled):
        run_wait(Tail(FOUND), stopping=lambda: True)


def test_log_tail_reads_only_new_whole_lines(tmp_path):
    from game_hub.maa_update import LogTail
    debug = tmp_path / 'debug'; debug.mkdir()
    (debug / 'mxu-tauri.log').write_text('old line\n', encoding='utf-8')
    tail = LogTail(tmp_path)
    assert tail.read() == ''
    with (debug / 'mxu-tauri.log').open('a', encoding='utf-8') as handle:
        handle.write('new line\nhalf')
    (debug / '2026-10-28-5.log').write_text('检查更新\n', encoding='utf-8')
    assert sorted(tail.read().splitlines()) == ['new line', '检查更新']
    with (debug / 'mxu-tauri.log').open('a', encoding='utf-8') as handle:
        handle.write(' done\n')
    assert tail.read().rstrip() == 'half done'
    assert LogTail(tmp_path / 'missing').read() == ''
