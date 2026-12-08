"""StarRail 每日实训 not full (user, 2026-11-13): claim, end not complete without a pause, the run goes on.

Single account: the game is left on the 每日实训 page after the last item. Several accounts: no return; the run's
result names those accounts as one error pop-up that stays on screen."""
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from game_hub.native import accounts as accounts_module
from game_hub.native.accounts import Accounts
from game_hub.native.adapter import NativeAdapter
from game_hub.native.config import NativeCatalog, NativeConfig
from game_hub.native.session import Attention, Word
from game_hub.native.starrail import StarRail, TrainingNotFull
from game_hub.native.ui import UI
from game_hub.service import Hub
from game_hub.store import Store
from game_hub.worker import execute_one

FIX = Path(__file__).parent / 'fixtures'


def daily_words():
    data = json.loads((FIX / 'starrail-daily-not-full.json').read_text(encoding='utf-8'))
    return [Word(w['text'], tuple(w['box']), w['score']) for w in data['words']]


def training(words, monkeypatch):
    completed = [Word('sr_training_reward_completed', (420, 300, 60, 60), .97)] * 2
    session = SimpleNamespace(read=lambda: list(words), evidence=Mock(), click=Mock(), key=Mock(), sleep=Mock(),
                              template=lambda name, region=None, threshold=.9: completed if name == 'sr_training_reward_completed' else [])
    monkeypatch.setattr(StarRail, 'enter', lambda self, task: None)
    return StarRail(UI(session, 'starrail', Mock())), session


def test_open_task_cards_mean_not_full_after_claiming(monkeypatch):
    operations, session = training(daily_words(), monkeypatch)
    # This frame's open cards include 「使用1次「万能合成机」」: tried once (here it cannot finish), then reported.
    tried = []
    monkeypatch.setattr(StarRail, 'synthesize', lambda self: tried.append(1) or (_ for _ in ()).throw(Attention('未合成')))
    with pytest.raises(TrainingNotFull, match='活跃度未满'):
        operations.daily()
    assert tried == [1]
    session.click.assert_not_called()
    session.evidence.assert_any_call('daily-not-full')
    session.evidence.assert_any_call('sr-synth-not-done')


def test_without_open_task_cards_the_state_stays_unknown(monkeypatch):
    words = [w for w in daily_words() if w.text not in ('前往', '进行中')]
    operations, _ = training(words, monkeypatch)
    with pytest.raises(Attention) as raised:
        operations.daily()
    assert not isinstance(raised.value, TrainingNotFull)


# ---- single account ---------------------------------------------------------------------------------

def single_run(tmp_path, monkeypatch, daily_error, back_error=None):
    store = Store(tmp_path / 'data')
    exe = tmp_path / 'Fixture.exe'
    exe.write_bytes(b'isolated')
    profile = NativeCatalog(store, 'starrail').save(
        NativeConfig(game='starrail', game_path=str(exe), window_title='Fixture', tasks=['assignments', 'daily', 'pass']))
    Hub(store).submit(profile['id'], 'training')
    claimed = store.claim()
    calls = []

    def execute(task):
        calls.append(task)
        if task == 'daily':
            raise daily_error
        return '已确认'

    def back():
        calls.append('back')
        if back_error:
            raise back_error
    paused = []
    session = SimpleNamespace(focus=Mock(), check=lambda: None, close=Mock(), evidence=Mock(), release_left=Mock(),
                              reset_regain=Mock(), deadline=1000.0)
    engine = SimpleNamespace(execute=execute, started=True, return_to_training=back)
    monkeypatch.setattr('game_hub.native.adapter.desktop_ready', lambda: (True, ''))
    adapter = NativeAdapter(store, lambda *_: session, lambda *_: engine, decision_wait=1, sleep=paused.append)
    execute_one(store, adapter, claimed, lambda: False)
    return store, store.run(claimed['id']), calls, paused


def test_single_account_ends_unfinished_without_pause_and_returns_to_the_page_once(tmp_path, monkeypatch):
    store, run, calls, paused = single_run(tmp_path, monkeypatch, TrainingNotFull('每日实训活跃度未满；已领取可领取的奖励'))
    assert calls == ['assignments', 'daily', 'pass', 'back'] and paused == []
    assert [i['status'] for i in run['items']] == ['succeeded', 'needs_attention', 'succeeded']
    assert run['status'] == 'needs_attention' and '每日实训活跃度未满' in run['message']
    logs = [e['message'] for e in store.events(run['id'])]
    assert '已回到每日实训页' in logs and not any('需要你处理' in m for m in logs)
    assert [n['level'] for n in store.notifications(pending=True)['items']] == ['warning']  # the result only


def test_single_account_return_failure_changes_no_result(tmp_path, monkeypatch):
    error = TrainingNotFull('每日实训活跃度未满；已领取可领取的奖励')
    _, reached, *_ = single_run(tmp_path / 'a', monkeypatch, error)
    store, failed, calls, _ = single_run(tmp_path / 'b', monkeypatch, error, back_error=Attention('手机菜单入口无法唯一定位'))
    assert calls[-1] == 'back'
    assert (failed['status'], failed['message'], [i['status'] for i in failed['items']]) == \
           (reached['status'], reached['message'], [i['status'] for i in reached['items']])
    assert any('未能回到每日实训页' in e['message'] for e in store.events(failed['id']))


def test_unknown_training_state_is_skipped_and_never_returns(tmp_path, monkeypatch):
    # Less certain than 'not full': no longer a pause since 2026-12-05 (user: 卡住的话不要停下 跳过), still never
    # reported complete and never a return to the page.
    _, run, calls, paused = single_run(tmp_path, monkeypatch, Attention('每日实训活跃度未满，或奖励状态尚无法确认；未报告日常完成'))
    assert not paused and 'back' not in calls
    assert run['items'][1]['status'] == 'needs_attention'


# ---- several accounts -------------------------------------------------------------------------------

@pytest.fixture
def registry(monkeypatch):
    state = {'login': {'MIHOYOSDK_ADL_PROD_CN_h1': [3, 'original']}}
    monkeypatch.setattr(accounts_module, 'read_login', lambda game: dict(state['login']))
    monkeypatch.setattr(accounts_module, 'write_login', lambda game, values: state.__setitem__('login', dict(values)))
    monkeypatch.setattr(accounts_module, 'close_game', lambda *a, **k: None)
    monkeypatch.setattr('game_hub.native.adapter.desktop_ready', lambda: (True, ''))
    return state


def accounts_run(tmp_path, not_full, names=('A', 'B', 'C'), stuck=()):
    store = Store(tmp_path / 'data')
    exe = tmp_path / 'Fixture.exe'
    exe.write_bytes(b'isolated')
    profile = NativeCatalog(store, 'starrail').save(
        NativeConfig(game='starrail', game_path=str(exe), window_title='Fixture', tasks=['daily', 'pass']))
    saved = Accounts(store, 'starrail')
    for i, name in enumerate(names, 1):
        saved.add_current(f'1000000{i}', {'MIHOYOSDK_ADL_PROD_CN_h1': [3, str(i).encode().hex()]}, name)
    Hub(store).submit(profile['id'], 'accounts')
    claimed = store.claim()
    executed, back = [], Mock()

    class Engine:
        def __init__(self, session):
            self.s, self.ui = session, SimpleNamespace(s=session)
            self.return_to_training = back

        def enter_account(self, uid, login):
            self.name = names[int(uid[-1]) - 1]
            return '已确认'

        def execute(self, task):
            executed.append((self.name, task))
            if task == 'daily' and self.name in not_full:
                raise TrainingNotFull('每日实训活跃度未满；已领取可领取的奖励')
            if task == 'pass' and self.name in stuck:
                raise Attention('无名勋礼页无法确认')
            return '已确认'
    session = lambda *_: SimpleNamespace(focus=Mock(), check=lambda: None, close=Mock(), evidence=Mock(),
                                         release_left=Mock(), deadline=1000.0)
    adapter = NativeAdapter(store, session, lambda s, c, l: Engine(s), decision_wait=1,
                            sleep=Mock(side_effect=AssertionError('no pause')))
    execute_one(store, adapter, claimed, lambda: False)
    return store, store.run(claimed['id']), executed, back


def test_several_accounts_post_one_persistent_error_naming_them_and_never_return(tmp_path, registry):
    store, run, executed, back = accounts_run(tmp_path, {'A', 'C'})
    assert executed == [(n, t) for n in 'ABC' for t in ('daily', 'pass')]
    back.assert_not_called()
    assert run['status'] == 'needs_attention'
    assert run['message'] == '每日实训活跃度未满：A、C（其余 4 项已完成）'
    shown = store.notifications(pending=True)['items']
    assert [(n['level'], n['run_id']) for n in shown] == [('error', run['id'])]
    assert 'A、C' in shown[0]['message']
    assert [i['status'] for i in run['items']] == ['needs_attention', 'succeeded', 'succeeded', 'succeeded',
                                                    'needs_attention', 'succeeded']


def test_all_trainings_full_post_no_error(tmp_path, registry):
    store, run, _, back = accounts_run(tmp_path, set())
    assert run['status'] == 'succeeded'
    assert [n['level'] for n in store.notifications(pending=True)['items']] == ['success']
    back.assert_not_called()


def test_a_stuck_item_on_one_account_is_skipped_and_the_record_stays(tmp_path, registry):
    # User 2026-12-05: skip stuck items, one record at the end.
    store, run, executed, back = accounts_run(tmp_path, set(), stuck={'B'})
    assert executed == [(n, t) for n in 'ABC' for t in ('daily', 'pass')]    # no pause, accounts after B still run
    assert run['status'] == 'needs_attention' and run['message'].startswith('未完成 1 项：')
    assert '无名勋礼页无法确认' in run['message'] and run['message'].endswith('其余 5 项已完成')
    assert [n['level'] for n in store.notifications(pending=True)['items']] == ['error']
