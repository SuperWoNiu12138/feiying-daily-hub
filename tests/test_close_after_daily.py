"""The per-game switch that closes a game once its whole daily run has succeeded."""
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from game_hub import preferences
from game_hub.app import create_app
from game_hub.native.session import Attention
from game_hub.store import Store
from game_hub.worker import execute_one

GAME = r'D:\games\StarRail.exe'


@pytest.fixture
def closed(monkeypatch):
    calls = []

    def close(game_path, log=None, sleep=None):
        calls.append(str(game_path))
        return True
    monkeypatch.setattr('game_hub.native.accounts.close_game', close)
    return calls


def run_game(tmp_path, *, wanted=('starrail',), game='starrail', result=('succeeded', '完成'), stopping=False, **snapshot):
    store = Store(tmp_path)
    preferences.save(store, close_after_daily=list(wanted))
    profile = {'id': 'p-' + game, 'game': game, 'name': game, 'tasks': [{'id': 'daily', 'name': 'daily', 'label': '日常'}]}
    store.submit(profile, {'engine': 'native', 'config': {'game_path': GAME}, **snapshot}, None)
    claimed = store.claim()
    execute_one(store, SimpleNamespace(execute=lambda run, stop: result), claimed, lambda: stopping)
    return store, store.run(claimed['id'])


def messages(store, run):
    return [event['message'] for event in store.events(run['id'])]


def test_a_whole_daily_run_that_succeeded_closes_the_game(tmp_path, closed):
    store, run = run_game(tmp_path)
    assert closed == [GAME]
    assert run['status'] == 'succeeded'
    assert any('已关闭游戏' in text for text in messages(store, run))


def test_the_switch_is_off_by_default_and_per_game(tmp_path, closed):
    run_game(tmp_path / 'off', wanted=())
    run_game(tmp_path / 'other', wanted=('zzz',))
    assert closed == []


@pytest.mark.parametrize('status', ['needs_attention', 'failed', 'cancelled', 'unknown'])
def test_a_run_that_did_not_fully_succeed_leaves_the_game_open(tmp_path, closed, status):
    _, run = run_game(tmp_path, result=(status, '没有完成'))
    assert closed == [] and run['status'] == status


def test_stopping_as_the_run_ends_leaves_the_game_open(tmp_path, closed):
    run_game(tmp_path, stopping=True)
    assert closed == []


@pytest.mark.parametrize('scope', [{'selected_tasks': ['power']}, {'navigation_only': True}, {'settlement_inspect': True},
                                   {'settlement_apply': True}, {'battle_check': True}, {'navigation_stage_ids': ['a']},
                                   {'zzz_material_check': 'team'}, {'zzz_disc_check': 'navigate'}, {'launch_only': True}])
def test_partial_and_calibration_runs_leave_the_game_open(tmp_path, closed, scope):
    run_game(tmp_path, **scope)
    assert closed == []


def test_multi_account_runs_already_close_the_game_themselves(tmp_path, closed):
    run_game(tmp_path, accounts=['a1'])
    assert closed == []


def test_a_game_that_was_not_running_is_only_noted(tmp_path, monkeypatch):
    monkeypatch.setattr('game_hub.native.accounts.close_game', lambda *a, **k: False)
    store, run = run_game(tmp_path)
    assert run['status'] == 'succeeded'
    assert any('没有找到' in text for text in messages(store, run))
    assert not store.notifications(after=0)['items'][1:]  # only the run's own result, no warning toast


@pytest.mark.parametrize('error', [Attention('游戏没有退出'), OSError('拒绝访问'), RuntimeError('意外')])
def test_failing_to_close_warns_but_keeps_the_result(tmp_path, monkeypatch, error):
    def close(*_, **__):
        raise error
    monkeypatch.setattr('game_hub.native.accounts.close_game', close)
    store, run = run_game(tmp_path)
    assert run['status'] == 'succeeded' and run['message'] == '完成'
    assert any(event['level'] == 'warning' and '没能关闭' in event['message'] for event in store.events(run['id']))


def test_endfield_closes_the_game_maaend_is_connected_to_and_nothing_else(tmp_path, closed, monkeypatch):
    specs = []

    def spec(catalog, instance_id):
        specs.append(instance_id)
        return 'Launcher.exe', r'D:\games\Endfield.exe', 'Endfield'
    monkeypatch.setattr('game_hub.endfield_launcher.launch_spec', spec)
    store = Store(tmp_path)
    preferences.save(store, close_after_daily=['endfield'])
    profile = {'id': 'endfield:current', 'game': 'endfield', 'name': '终末地',
               'tasks': [{'id': 'daily', 'name': 'daily', 'label': '日常'}]}
    store.submit(profile, {'engine': 'maa_current', 'instance_id': 'i1'}, None)
    claimed = store.claim()
    execute_one(store, SimpleNamespace(execute=lambda run, stop: ('succeeded', '完成')), claimed, lambda: False)
    assert specs == ['i1'] and closed == [r'D:\games\Endfield.exe']


def test_older_tool_profiles_have_no_game_to_close(tmp_path, closed):
    store = Store(tmp_path)
    preferences.save(store, close_after_daily=['zzz'])
    profile = {'id': 'p-od', 'game': 'zzz', 'name': 'zzz', 'tasks': [{'id': 'daily', 'name': 'daily', 'label': '日常'}]}
    store.submit(profile, {'engine': 'onedragon'}, None)
    claimed = store.claim()
    execute_one(store, SimpleNamespace(execute=lambda run, stop: ('succeeded', '完成')), claimed, lambda: False)
    assert closed == []


def test_api_saves_the_choice_on_its_own_and_refuses_unknown_games(tmp_path):
    with TestClient(create_app(tmp_path / 'data', start_worker=False)) as client:
        assert client.get('/api/preferences').json()['close_after_daily'] == []
        saved = client.put('/api/preferences', json={'close_after_daily': ['zzz', 'endfield']}).json()
        assert saved['close_after_daily'] == ['endfield', 'zzz'] and saved['theme'] == 'feiying'
        kept = client.put('/api/preferences', json={'theme': 'plain'}).json()
        assert kept['close_after_daily'] == ['endfield', 'zzz']
        assert client.put('/api/preferences', json={'close_after_daily': []}).json()['close_after_daily'] == []
        assert client.put('/api/preferences', json={'close_after_daily': ['genshin']}).status_code == 422
