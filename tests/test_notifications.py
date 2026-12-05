import pytest
from fastapi.testclient import TestClient

from game_hub.app import create_app
from game_hub.notifications import NotificationPump, clickable_tray_class, show_run_script
from game_hub.store import Store


def run(store):
    profile=store.save_profile({'id':'fixture','name':'隔离配置','tasks':[{'id':'email','name':'email','label':'邮件'}]},'fixture',60,True)
    return store.submit(profile,{},None)[0]


@pytest.mark.parametrize('status,level', [('succeeded','success'),('failed','error'),('needs_attention','warning'),('unknown','warning')])
def test_terminal_results_persist_and_deliver_once(tmp_path,status,level):
    store=Store(tmp_path);task=run(store)
    baseline=store.notifications()['cursor']
    store.finish(task['id'],status,'明确的任务结果')
    store.finish(task['id'],status,'明确的任务结果')
    result=Store(tmp_path).notifications(baseline)
    assert len(result['items'])==1 and result['items'][0]['level']==level
    assert result['items'][0]['run_id']==task['id']
    delivered=[]
    pump=NotificationPump(store,lambda *args:delivered.append(args))
    pump.poll();pump.poll()
    assert len(delivered)==1 and '明确的任务结果' in delivered[0][0]
    assert store.notifications(pending=True)['items']==[]


def test_delivery_failure_remains_pending_and_warnings_are_not_silent(tmp_path):
    store=Store(tmp_path);task=run(store)
    store.event(task['id'],'普通进度')
    assert store.notifications(0)['items']==[]
    store.event(task['id'],'需要检查窗口','warning')
    def fail(*_):raise RuntimeError('Windows unavailable')
    with pytest.raises(RuntimeError):NotificationPump(store,fail).poll()
    assert len(store.notifications(pending=True)['items'])==1
    NotificationPump(store,lambda *_:False).poll()
    assert len(store.notifications(pending=True)['items'])==1
    NotificationPump(store,lambda *_:True).poll()
    assert store.notifications(pending=True)['items']==[]


def test_queued_cancellation_and_notification_api_do_not_run_games(tmp_path):
    store=Store(tmp_path/'data');task=run(store)
    store.cancel(task['id'])
    assert store.notifications(0)['items'][0]['title']=='任务已停止'
    with TestClient(create_app(store.directory,start_worker=False)) as client:
        baseline=client.get('/api/notifications').json()
        assert baseline['items']==[]
        assert client.post('/api/notifications/test').status_code==200
        items=client.get('/api/notifications',params={'after':baseline['cursor']}).json()['items']
        assert len(items)==1 and items[0]['level']=='success' and items[0]['run_id'] is None
    assert len(store.runs())==1 and store.run(task['id'])['status']=='cancelled'


def test_windows_balloon_click_is_routed_without_swallowing_tray_events():
    events=[]
    class Base:
        def _on_notify(self,w,l):events.append(('base',w,l))
    tray=clickable_tray_class(Base)()
    tray.notification_click=lambda:events.append('click')
    tray._on_notify(0,0x405);tray._on_notify(4,5)
    assert events==['click',('base',4,5)]
    assert 'hub-notification-click' in show_run_script('fixture-run')


def test_windows_toasts_wait_while_a_run_is_playing_a_game(tmp_path):
    store=Store(tmp_path);first=run(store)
    assert store.claim()['id']==first['id'] and store.driving_game()
    store.finish(first['id'],'succeeded','第一个游戏完成')
    store.notice('开机自动执行','已按顺序加入队列')
    second=run(store);playing=store.claim()
    assert playing['id']==second['id'] and store.driving_game()
    delivered=[]
    pump=NotificationPump(store,lambda *args:delivered.append(args))
    pump.poll()
    assert delivered==[] and len(store.notifications(pending=True)['items'])==2
    store.update(second['id'],items=[{**item,'status':'waiting_user'} for item in playing['items']])
    assert not store.driving_game()
    pump.poll();pump.poll()
    assert [args[0] for args in delivered]==['隔离配置：第一个游戏完成','已按顺序加入队列']
    store.update(second['id'],items=playing['items'])
    assert store.driving_game()
    store.finish(second['id'],'succeeded','完成')
    assert not store.driving_game()


def test_page_notices_skip_the_windows_toast_while_a_game_is_played(tmp_path):
    from types import SimpleNamespace
    from game_hub.desktop import DesktopApi
    store=Store(tmp_path);task=run(store);sent=[]
    api=DesktopApi();api._lifecycle=SimpleNamespace(directory=tmp_path,notify=lambda *args:sent.append(args))
    store.claim();api.notify('操作未完成','提示')
    assert sent==[]
    store.finish(task['id'],'succeeded','完成');api.notify('操作未完成','提示')
    assert sent==[('操作未完成','提示')]
