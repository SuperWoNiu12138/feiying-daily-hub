"""A failed daily item is skipped and the rest run; one record pops up at the end and stays (user 2026-12-05:
之后某一项卡住的话不要停下 跳过 然后最后弹一个记录就可以了). Only a game window taken by the user or by another
program still pauses for the user: continue retries it, skip moves on, stop ends the run."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from game_hub.native.adapter import NativeAdapter
from game_hub.native.config import NativeCatalog, NativeConfig
from game_hub.native.session import Attention, WindowContested, WindowTaken
from game_hub.service import Hub
from game_hub.store import Conflict, Store
from game_hub.worker import execute_one


def queued(tmp_path, key='pause'):
    store = Store(tmp_path / 'data')
    exe = tmp_path / 'Fixture.exe'
    exe.write_bytes(b'isolated')
    config = NativeConfig(game='zzz', game_path=str(exe), window_title='Fixture', tasks=['daily', 'pass', 'shop'])
    profile = NativeCatalog(store, 'zzz').save(config)
    Hub(store).submit(profile['id'], key)
    return store, store.claim()


def session_fixture():
    return SimpleNamespace(focus=Mock(), check=lambda: None, close=lambda: None, evidence=Mock(),
                           release_left=Mock(), reset_regain=Mock(), deadline=1000.0)


def run_with_choice(tmp_path, monkeypatch, choice, failures=1):
    store, claimed = queued(tmp_path, 'pause-' + choice)
    executed = []
    def execute(task):
        executed.append(task)
        if task == 'shop' and executed.count('shop') <= failures:
            raise WindowTaken('你在操作其他窗口，已暂停并且不再抢前台')
        return '已确认'
    seen = []
    def sleep(_):
        # The user answers while the executor is waiting; the item must be paused.
        item = next(i for i in store.run(claimed['id'])['items'] if i['id'] == 'shop')
        seen.append((item['status'], item.get('reason')))
        store.resolve(claimed['id'], 'shop', choice)
    session = session_fixture()
    engine = SimpleNamespace(execute=execute, started=True)
    monkeypatch.setattr('game_hub.native.adapter.desktop_ready', lambda: (True, ''))
    adapter = NativeAdapter(store, lambda *_: session, lambda *_: engine, decision_wait=60, sleep=sleep)
    execute_one(store, adapter, claimed, lambda: False)
    return store, claimed, executed, seen, session, engine


def test_continue_retries_the_same_item_after_the_user_fixed_the_game(tmp_path, monkeypatch):
    store, claimed, executed, seen, session, engine = run_with_choice(tmp_path, monkeypatch, 'continue')
    assert seen == [('waiting_user', '你在操作其他窗口，已暂停并且不再抢前台')]
    assert executed == ['shop', 'shop', 'daily', 'pass']
    result = store.run(claimed['id'])
    assert result['status'] == 'succeeded'
    assert all('decision' not in i and 'reason' not in i for i in result['items'])
    session.release_left.assert_called_once()
    assert session.focus.call_count == 2         # run start, then only after the user said continue
    assert engine.started is False               # the screen is re-checked before the retry
    logs = [e['message'] for e in store.events(claimed['id'])]
    assert any('需要你处理「录像店经营」' in m for m in logs) and '重试：录像店经营' in logs


def test_skip_marks_the_item_and_finishes_the_rest(tmp_path, monkeypatch):
    store, claimed, executed, _, session, _ = run_with_choice(tmp_path, monkeypatch, 'skip')
    assert executed == ['shop', 'daily', 'pass']
    result = store.run(claimed['id'])
    assert result['status'] == 'needs_attention' and '你选择了跳过' in result['message']
    assert {i['id']: i['status'] for i in result['items']} == {'shop': 'needs_attention', 'daily': 'succeeded', 'pass': 'succeeded'}
    session.focus.assert_called_once()           # run start only; skipping never regains the window
    session.reset_regain.assert_called_once()    # the answer in the platform hands the turn back to the game


def test_stop_ends_the_run_and_leaves_the_rest_unexecuted(tmp_path, monkeypatch):
    store, claimed, executed, _, _, _ = run_with_choice(tmp_path, monkeypatch, 'stop')
    assert executed == ['shop']
    result = store.run(claimed['id'])
    assert result['status'] == 'needs_attention' and '你选择了停止任务' in result['message']
    assert {i['id']: i['status'] for i in result['items']} == {'shop': 'needs_attention', 'daily': 'skipped', 'pass': 'skipped'}


def test_a_retry_that_fails_again_pauses_again(tmp_path, monkeypatch):
    store, claimed, executed, seen, _, _ = run_with_choice(tmp_path, monkeypatch, 'continue', failures=2)
    assert executed == ['shop', 'shop', 'shop', 'daily', 'pass'] and len(seen) == 2
    assert store.run(claimed['id'])['status'] == 'succeeded'


def test_cancel_while_waiting_stops_without_input(tmp_path, monkeypatch):
    store, claimed = queued(tmp_path, 'pause-cancel')
    session = session_fixture()
    engine = SimpleNamespace(execute=Mock(side_effect=WindowTaken('你在操作其他窗口，已暂停并且不再抢前台')), started=True)
    monkeypatch.setattr('game_hub.native.adapter.desktop_ready', lambda: (True, ''))
    stop = []
    adapter = NativeAdapter(store, lambda *_: session, lambda *_: engine, decision_wait=60,
                            sleep=lambda _: stop.append(store.cancel(claimed['id'])))
    execute_one(store, adapter, claimed, lambda: store.run(claimed['id'])['status'] == 'cancelling')
    result = store.run(claimed['id'])
    assert result['status'] == 'cancelled'
    assert next(i for i in result['items'] if i['id'] == 'shop')['status'] == 'cancelled'
    assert engine.execute.call_count == 1
    session.focus.assert_called_once()           # run start only


def test_no_answer_within_the_budget_keeps_the_old_skip_and_go_on(tmp_path, monkeypatch):
    store, claimed = queued(tmp_path, 'pause-timeout')
    executed = []
    def execute(task):
        executed.append(task)
        if task == 'shop':
            raise WindowTaken('你在操作其他窗口，已暂停并且不再抢前台')
        return '已确认'
    session = session_fixture()
    monkeypatch.setattr('game_hub.native.adapter.desktop_ready', lambda: (True, ''))
    clock = iter(range(0, 10000, 30))
    monkeypatch.setattr('game_hub.native.adapter.time.monotonic', lambda: next(clock))
    adapter = NativeAdapter(store, lambda *_: session, lambda *_: SimpleNamespace(execute=execute),
                            decision_wait=60, sleep=lambda _: None)
    execute_one(store, adapter, claimed, lambda: False)
    assert executed == ['shop', 'daily', 'pass']
    assert session.deadline > 1000.0           # waiting does not eat the run's game-time budget
    logs = [e['message'] for e in store.events(claimed['id'])]
    assert any('没有收到处理选择' in m for m in logs)


def test_another_program_taking_the_window_skips_the_item_without_waiting(tmp_path, monkeypatch):
    # 2026-12-28 run db732fb2: 清体力 and 录像店 each waited 30 minutes for an answer at 5 am, then the run dropped the rest.
    store, claimed = queued(tmp_path, 'contested')
    executed = []
    def execute(task):
        executed.append(task)
        if task in ('shop', 'daily'):
            raise WindowContested('其他程序反复抢走游戏窗口（5 次）')
        return '已确认'
    session = session_fixture()
    session.reset_regain = Mock()
    monkeypatch.setattr('game_hub.native.adapter.desktop_ready', lambda: (True, ''))
    def never(_): raise AssertionError('waited for the user')
    adapter = NativeAdapter(store, lambda *_: session, lambda *_: SimpleNamespace(execute=execute), sleep=never)
    execute_one(store, adapter, claimed, lambda: False)
    assert executed == ['shop', 'daily', 'pass']
    assert session.reset_regain.call_count == 2          # each next item has its own budget
    result = store.run(claimed['id'])
    assert [i['status'] for i in result['items']] == ['needs_attention', 'needs_attention', 'succeeded']
    assert '其他程序反复抢走游戏窗口' in result['message']


def test_resolve_only_accepts_a_paused_item(tmp_path):
    store, claimed = queued(tmp_path, 'pause-resolve')
    with pytest.raises(Conflict):
        store.resolve(claimed['id'], 'shop', 'continue')
    with pytest.raises(ValueError):
        store.resolve(claimed['id'], 'shop', 'retry-forever')
    with pytest.raises(KeyError):
        store.resolve('missing', 'shop', 'skip')


def test_mood_shows_attention_while_a_run_waits_for_the_user(tmp_path):
    from game_hub.mood import current_mood
    store, claimed = queued(tmp_path, 'pause-mood')
    assert current_mood(store) == 'working'
    items = claimed['items']
    items[0]['status'] = 'waiting_user'
    store.update(claimed['id'], items=items)
    assert current_mood(store) == 'attention'


def test_rest_and_mcp_expose_the_same_resolve(tmp_path):
    from fastapi.testclient import TestClient
    from game_hub.app import create_app
    from game_hub.mcp_server import create_mcp
    store, claimed = queued(tmp_path, 'pause-api')
    items = claimed['items']
    next(i for i in items if i['id'] == 'shop')['status'] = 'waiting_user'
    store.update(claimed['id'], items=items)
    app = create_app(store.directory, start_worker=False)
    with TestClient(app) as client:
        bad = client.post(f"/api/runs/{claimed['id']}/resolve", json={'item_id': 'shop', 'action': 'later'})
        assert bad.status_code == 422
        ok = client.post(f"/api/runs/{claimed['id']}/resolve", json={'item_id': 'shop', 'action': 'skip'})
        assert ok.status_code == 200
        assert next(i for i in ok.json()['items'] if i['id'] == 'shop')['decision'] == 'skip'
    assert 'resolve_run' in [t.name for t in create_mcp(Hub(store))._tool_manager.list_tools()]


def test_a_window_taken_away_pops_up_once_per_problem_and_once_for_the_result(tmp_path, monkeypatch):
    # User 2026-11-12: too many pop-ups while stuck. Nobody answers; every item finds the window taken.
    store, claimed = queued(tmp_path, 'stuck')
    baseline = store.notifications()['cursor']
    def execute(task):
        raise WindowTaken('你在操作其他窗口，已暂停并且不再抢前台')
    monkeypatch.setattr('game_hub.native.adapter.desktop_ready', lambda: (True, ''))
    adapter = NativeAdapter(store, lambda *_: session_fixture(), lambda *_: SimpleNamespace(execute=execute, started=True),
                            decision_wait=0, sleep=lambda _: None)
    execute_one(store, adapter, claimed, lambda: False)
    items = store.notifications(baseline)['items']
    assert len(items) == 2                                  # the first pause, then the run's result
    assert items[0]['title'] == '任务需要留意' and '需要你处理' in items[0]['message']
    assert items[1]['run_id'] == claimed['id'] and '需要你处理' not in items[1]['message']
    logs = [e['message'] for e in store.events(claimed['id'])]
    assert sum('需要你处理' in m for m in logs) == 2           # both pauses are still in the log
    assert any(m.startswith('未完成：') for m in logs) and any('30 分钟内没有收到' in m for m in logs)


def test_a_stuck_item_is_skipped_without_a_pause_and_one_record_stays_at_the_end(tmp_path, monkeypatch):
    store, claimed = queued(tmp_path, 'skip-on')
    baseline = store.notifications()['cursor']
    executed = []
    def execute(task):
        executed.append(task)
        if task in ('shop', 'daily'):                       # two failures in a row no longer end the game's list
            raise Attention({'shop': '等待画面超时：饼铺签到对话', 'daily': '没有找到「汀曼大师」，未发送F'}[task])
        return '已确认'
    session = session_fixture()
    monkeypatch.setattr('game_hub.native.adapter.desktop_ready', lambda: (True, ''))
    waited = []
    adapter = NativeAdapter(store, lambda *_: session, lambda *_: SimpleNamespace(execute=execute, started=True),
                            decision_wait=60, sleep=waited.append)
    execute_one(store, adapter, claimed, lambda: False)
    assert executed == ['shop', 'daily', 'pass'] and waited == []
    result = store.run(claimed['id'])
    assert {i['id']: i['status'] for i in result['items']} == {'shop': 'needs_attention', 'daily': 'needs_attention',
                                                               'pass': 'succeeded'}
    assert result['message'] == ('未完成 2 项：录像店经营（等待画面超时：饼铺签到对话）；'
                                 '活跃度奖励（没有找到「汀曼大师」，未发送F）。其余 1 项已完成')
    items = store.notifications(baseline)['items']
    assert len(items) == 1 and items[0]['level'] == 'error'           # one record, stays until closed
    assert result['message'] in items[0]['message']
    logs = [e['message'] for e in store.events(claimed['id'])]
    assert not any('需要你处理' in m for m in logs)
    assert any(m.startswith('未完成：录像店经营') and '已跳过，继续剩余项目' in m for m in logs)
    assert session.release_left.call_count == 2
