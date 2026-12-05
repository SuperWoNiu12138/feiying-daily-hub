"""Multi-account dailies: encrypted saved accounts, login snapshots, and one run that goes through each account."""
import secrets
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from game_hub.native import accounts as accounts_module
from game_hub.native.accounts import (AccountMismatch, Accounts, NeedsLogin, login_expired, protect, read_login,
                                      read_uid, unprotect, write_login)
from game_hub.native.adapter import NativeAdapter
from game_hub.native.config import NativeCatalog, NativeConfig
from game_hub.native.session import Attention, Word
from game_hub.service import Hub
from game_hub.store import Store
from game_hub.worker import execute_one


def test_dpapi_round_trip_never_stores_plain_text():
    sealed = protect('secret-pass')
    assert 'secret-pass' not in sealed and unprotect(sealed) == 'secret-pass'


@pytest.fixture
def test_key(monkeypatch):
    import winreg
    path = r'Software\FeiyingDailyHubTest\\' + secrets.token_hex(4)
    monkeypatch.setitem(accounts_module.REGISTRY, 'zzz', path)
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, path) as key:
        winreg.SetValueEx(key, 'MIHOYOSDK_DEVICE_FP_h1', 0, winreg.REG_BINARY, b'device')
    yield path
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_ALL_ACCESS) as key:
        while True:
            try:
                winreg.DeleteValue(key, winreg.EnumValue(key, 0)[0])
            except OSError:
                break
    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)


def test_login_snapshot_touches_only_login_values(test_key):
    import winreg
    assert read_login('zzz') == {}
    write_login('zzz', {'MIHOYOSDK_ADL_PROD_CN_h1': [winreg.REG_BINARY, 'YWJj']})
    assert read_login('zzz') == {'MIHOYOSDK_ADL_PROD_CN_h1': [winreg.REG_BINARY, 'YWJj']}
    write_login('zzz', {})
    assert read_login('zzz') == {}
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, test_key) as key:
        assert winreg.QueryValueEx(key, 'MIHOYOSDK_DEVICE_FP_h1')[0] == b'device'
    with pytest.raises(ValueError):
        write_login('zzz', {'MIHOYOSDK_DEVICE_FP_h1': [winreg.REG_BINARY, 'YWJj']})


def test_saved_accounts_keep_the_login_out_of_the_listing(tmp_path):
    store = Store(tmp_path / 'data')
    saved = Accounts(store, 'zzz')
    first = saved.add_current('10000001', {'MIHOYOSDK_ADL_PROD_CN_h1': [3, 'YQ==']}, '大号')
    assert first == {**first, 'name': '大号', 'uid_tail': '0001', 'enabled': True, 'status': 'ok'}
    # Saving the same UID again refreshes it instead of adding a copy.
    saved.add_current('10000001', {'MIHOYOSDK_ADL_PROD_CN_h1': [3, 'Yg==']}, '大号')
    saved.add_current('10000002', {'MIHOYOSDK_ADL_PROD_CN_h1': [3, 'Yw==']}, '')
    listing = saved.listing()
    assert [a['name'] for a in listing] == ['大号', '账号 0002']
    assert not {'uid', 'login', 'username', 'password'} & set(listing[0])
    assert saved.login_values(saved.get(first['id'])) == {'MIHOYOSDK_ADL_PROD_CN_h1': [3, 'Yg==']}
    with pytest.raises(ValueError, match='登录记录'):
        saved.add_current('10000003', {}, 'x')


def test_passwords_saved_by_older_versions_are_dropped(tmp_path):
    store = Store(tmp_path / 'data')
    store.set_setting('accounts_zzz', [{'id': 'a1b2c3d4', 'uid': '10000001', 'name': 'A', 'login': 'x',
                                        'username': protect('me@x.cn'), 'password': protect('pa$$word!')}])
    assert Accounts(store, 'zzz').all() == [{'id': 'a1b2c3d4', 'uid': '10000001', 'name': 'A', 'login': 'x'}]
    assert 'password' not in str(store.setting('accounts_zzz'))


def test_update_reorders_renames_and_disables(tmp_path):
    saved = Accounts(Store(tmp_path / 'data'), 'starrail')
    a = saved.add_current('10000001', {'MIHOYOSDK_ADL_PROD_CN_h1': [3, 'YQ==']}, 'A')
    b = saved.add_current('10000002', {'MIHOYOSDK_ADL_PROD_CN_h1': [3, 'Yg==']}, 'B')
    listing = saved.update([{'id': b['id'], 'name': 'B2', 'enabled': False}, {'id': a['id'], 'name': 'A'}])
    assert [(x['name'], x['enabled']) for x in listing] == [('B2', False), ('A', True)]
    assert [x['id'] for x in saved.enabled()] == [a['id']]
    with pytest.raises(ValueError, match='已变化'):
        saved.update([{'id': a['id'], 'name': 'A'}])
    with pytest.raises(ValueError, match='1–30'):
        saved.update([{'id': b['id'], 'name': ' '}, {'id': a['id'], 'name': 'A'}])
    assert [x['id'] for x in saved.delete(b['id'])] == [a['id']]
    with pytest.raises(ValueError):
        Accounts(Store(tmp_path / 'other'), 'endfield')


def test_login_page_marks_the_saved_login_expired():
    with pytest.raises(NeedsLogin, match='保存当前账号'):
        login_expired('小号')()


def uid_session(texts):
    reads = iter(texts)
    session = SimpleNamespace(read=Mock(), sleep=Mock())
    session.ocr_region = lambda region, threshold=.5: [Word(*next(reads))] if True else []
    return session


def test_uid_needs_two_equal_confident_reads():
    session = uid_session([('UID:12345678', (0, 0, 1, 1), .99), ('UID: 12345678', (0, 0, 1, 1), .97)])
    assert read_uid(session, 'zzz') == '12345678'
    session = uid_session([('UID:12345678', (0, 0, 1, 1), .99), ('UID:12345670', (0, 0, 1, 1), .8)] +
                          [('UID:12345670', (0, 0, 1, 1), .8)] * 4)
    assert read_uid(session, 'zzz') is None


# ---- one queued run, several accounts -------------------------------------------------------------

def saved_profile(tmp_path, names=('A', 'B')):
    store = Store(tmp_path / 'data')
    exe = tmp_path / 'Fixture.exe'
    exe.write_bytes(b'isolated')
    config = NativeConfig(game='zzz', game_path=str(exe), window_title='Fixture', tasks=['daily', 'pass'])
    profile = NativeCatalog(store, 'zzz').save(config)
    saved = Accounts(store, 'zzz')
    ids = [saved.add_current(f'1000000{i}', {'MIHOYOSDK_ADL_PROD_CN_h1': [3, f'{i}'.encode().hex()]}, name)['id']
           for i, name in enumerate(names, 1)]
    return store, profile, saved, ids


@pytest.fixture
def registry(monkeypatch):
    state = {'login': {'MIHOYOSDK_ADL_PROD_CN_h1': [3, 'original']}, 'writes': [], 'closed': 0}

    def write(game, values):
        state['login'] = dict(values)
        state['writes'].append(dict(values))
    monkeypatch.setattr(accounts_module, 'read_login', lambda game: dict(state['login']))
    monkeypatch.setattr(accounts_module, 'write_login', write)
    monkeypatch.setattr(accounts_module, 'close_game', lambda *a, **k: state.__setitem__('closed', state['closed'] + 1))
    monkeypatch.setattr('game_hub.native.adapter.desktop_ready', lambda: (True, ''))
    return state


class Engine:
    def __init__(self, session, results, executed):
        self.ui, self.s = SimpleNamespace(s=session), session
        self.results, self.executed = results, executed

    def enter_account(self, uid, login):
        assert callable(login)
        outcome = self.results.get(uid)
        if isinstance(outcome, Exception):
            raise outcome
        return '已确认登录的是 UID 尾号 ' + uid[-4:]

    def execute(self, task):
        self.executed.append(task)
        return '已确认'


def run_accounts(store, profile, results, configs=None):
    Hub(store).submit(profile['id'], 'multi')
    claimed = store.claim()
    executed, sessions = [], []

    def session_factory(*_):
        session = SimpleNamespace(focus=Mock(), check=lambda: None, close=Mock(), evidence=Mock(),
                                  release_left=Mock(), deadline=1000.0)
        sessions.append(session)
        return session

    def engine_factory(session, config, _):
        if configs is not None:
            configs.append(config)
        return Engine(session, results, executed)
    adapter = NativeAdapter(store, session_factory, engine_factory, decision_wait=1, sleep=lambda _: None)
    execute_one(store, adapter, claimed, lambda: False)
    return store.run(claimed['id']), executed, sessions


def test_submit_expands_items_per_enabled_account_in_saved_order(tmp_path):
    store, profile, saved, ids = saved_profile(tmp_path, ('A', 'B', 'C'))
    saved.update([{'id': ids[2], 'name': 'C'}, {'id': ids[0], 'name': 'A'}, {'id': ids[1], 'name': 'B', 'enabled': False}])
    run = Hub(store).submit(profile['id'], 'expand')['run']
    assert [i['id'] for i in run['items']] == [ids[2] + ':daily', ids[2] + ':pass', ids[0] + ':daily', ids[0] + ':pass']
    assert run['items'][0]['label'] == 'C · 活跃度奖励'


def test_each_account_is_switched_verified_run_and_the_original_login_restored(tmp_path, registry):
    store, profile, saved, ids = saved_profile(tmp_path)
    result, executed, sessions = run_accounts(store, profile, {})
    assert result["status"] == "succeeded", result["message"]
    assert executed == ["daily", "pass", "daily", "pass"]
    assert len(sessions) == 2 and all(s.close.called for s in sessions)
    assert [s.evidence_prefix for s in sessions] == ['acct1-', 'acct2-']
    # Each account's own login is written before its start; the original comes back at the end.
    assert [w['MIHOYOSDK_ADL_PROD_CN_h1'][1] for w in registry['writes']] == ['31', '32', 'original']
    assert all(saved.get(i)['last_success'] for i in ids)
    logs = [e['message'] for e in store.events(result['id'])]
    assert '已把游戏的登录恢复为执行前的账号' in logs


def test_expired_login_skips_only_that_account_and_marks_it(tmp_path, registry):
    store, profile, saved, ids = saved_profile(tmp_path)
    result, executed, _ = run_accounts(store, profile, {'10000001': NeedsLogin('「A」保存的登录已失效')})
    assert executed == ['daily', 'pass']
    assert result['status'] == 'needs_attention' and '登录已失效' in result['message']
    assert [i['status'] for i in result['items']] == ['needs_attention'] * 2 + ['succeeded'] * 2
    assert saved.get(ids[0])['status'] == 'needs_login' and saved.get(ids[1])['status'] == 'ok'
    assert registry['writes'][-1]['MIHOYOSDK_ADL_PROD_CN_h1'][1] == 'original'


def test_two_uid_mismatches_in_a_row_stop_the_remaining_accounts(tmp_path, registry):
    store, profile, saved, ids = saved_profile(tmp_path, ('A', 'B', 'C'))
    wrong = AccountMismatch('游戏里登录的是另一个号')
    result, executed, sessions = run_accounts(store, profile, {'10000001': wrong, '10000002': wrong})
    assert executed == [] and len(sessions) == 2
    assert [i['status'] for i in result['items']][-2:] == ['skipped', 'skipped']


# ---- each account's own settings ------------------------------------------------------------------

def test_saved_settings_replace_only_that_group_and_keep_the_game_config(tmp_path):
    store, profile, saved, ids = saved_profile(tmp_path)
    base = NativeCatalog(store, 'zzz').config()
    own = {'tasks': {'tasks': ['coffee', 'daily']}, 'coffee': {'coffee': '拿铁', 'allow_coffee_purchase': True}}
    listing = saved.save_settings(ids[0], own, base)
    assert listing[0]['settings'] == own and listing[1]['settings'] == {}
    assert not {'uid', 'login'} & set(listing[0])
    # The game's own config and the fingerprint its profile was saved with are untouched.
    assert NativeCatalog(store, 'zzz').config() == base
    assert NativeCatalog(store, 'zzz').validate(store.profile(profile['id']))['config']['tasks'] == ['daily', 'pass']
    # A group left out follows the game's config again.
    assert saved.save_settings(ids[0], {'tasks': {'tasks': ['pass']}}, base)[0]['settings'] == {'tasks': {'tasks': ['pass']}}
    # Renaming, reordering and saving the login again keep the settings.
    saved.update([{'id': ids[1], 'name': 'B'}, {'id': ids[0], 'name': 'A2'}])
    saved.add_current('10000001', {'MIHOYOSDK_ADL_PROD_CN_h1': [3, 'YQ==']}, 'A3')
    assert saved.get(ids[0])['settings'] == {'tasks': {'tasks': ['pass']}}


def test_settings_outside_the_groups_or_invalid_ones_are_refused(tmp_path):
    store, _, saved, ids = saved_profile(tmp_path)
    base = NativeCatalog(store, 'zzz').config()
    for bad in ({'setup': {'game_path': 'x'}}, {'tasks': {'game_path': 'x'}}, {'tasks': {'login': 'x'}}):
        with pytest.raises(ValueError, match='不支持'):
            saved.save_settings(ids[0], bad, base)
    with pytest.raises(ValueError, match='请选择饮品'):
        saved.save_settings(ids[0], {'tasks': {'tasks': ['coffee']}}, base)
    with pytest.raises(ValueError, match='没有这个账号'):
        saved.save_settings('nobody', {}, base)
    assert saved.get(ids[0]).get('settings') is None


def test_submit_gives_each_account_its_own_items_and_leaves_out_one_with_nothing_to_do(tmp_path):
    store, profile, saved, ids = saved_profile(tmp_path, ('A', 'B', 'C'))
    base = NativeCatalog(store, 'zzz').config()
    saved.save_settings(ids[0], {'tasks': {'tasks': ['pass']}}, base)
    saved.save_settings(ids[2], {'tasks': {'tasks': []}}, base)
    run = Hub(store).submit(profile['id'], 'own')['run']
    assert [i['id'] for i in run['items']] == [ids[0] + ':pass', ids[1] + ':daily', ids[1] + ':pass']
    assert store.run(run['id'], internal=True)['snapshot']['accounts'] == ids[:2]


def test_single_item_runs_only_on_accounts_that_ticked_it(tmp_path):
    store, profile, saved, ids = saved_profile(tmp_path)
    base = NativeCatalog(store, 'zzz').config()
    saved.save_settings(ids[0], {'tasks': {'tasks': ['pass']}}, base)
    run = Hub(store).submit(profile['id'], 'one', task_ids=['daily'])['run']
    assert [i['id'] for i in run['items']] == [ids[1] + ':daily']
    store.cancel(run['id'])
    saved.save_settings(ids[1], {'tasks': {'tasks': ['pass']}}, base)
    with pytest.raises(ValueError, match='都没有勾选'):
        Hub(store).submit(profile['id'], 'none', task_ids=['daily'])


def test_each_account_runs_with_its_own_config(tmp_path, registry):
    store, profile, saved, ids = saved_profile(tmp_path)
    base = NativeCatalog(store, 'zzz').config()
    saved.save_settings(ids[0], {'tasks': {'tasks': ['coffee', 'pass']},
                                 'coffee': {'coffee': '拿铁', 'allow_coffee_purchase': True}}, base)
    configs = []
    result, executed, _ = run_accounts(store, profile, {}, configs)
    assert result['status'] == 'succeeded', result['message']
    assert executed == ['coffee', 'pass', 'daily', 'pass']
    assert [(c.tasks, c.coffee, c.allow_coffee_purchase) for c in configs] == [
        (['coffee', 'pass'], '拿铁', True), (['daily', 'pass'], '', False)]
    assert [c.game_path for c in configs] == [base.game_path] * 2


def test_an_account_whose_settings_became_invalid_is_reported_without_switching_to_it(tmp_path, registry):
    store, profile, saved, ids = saved_profile(tmp_path)
    base = NativeCatalog(store, 'zzz').config()
    saved.save_settings(ids[0], {'coffee': {'coffee': '拿铁', 'allow_coffee_purchase': True},
                                 'tasks': {'tasks': ['coffee']}}, base)
    # Taking the coffee group back by hand leaves its tick without a drink: the state a later change can produce.
    accounts = store.setting('accounts_zzz')
    accounts[0]['settings'].pop('coffee')
    store.set_setting('accounts_zzz', accounts)
    result, executed, sessions = run_accounts(store, profile, {})
    assert executed == ['daily', 'pass'] and len(sessions) == 1
    assert result['status'] == 'needs_attention' and '请选择饮品' in result['message']
    assert [i['status'] for i in result['items']] == ['needs_attention', 'succeeded', 'succeeded']
    assert len(registry['writes']) == 2  # only the valid account's login, then the original one
    assert saved.get(ids[0])['status'] == 'ok'


def test_a_run_queued_by_an_older_client_uses_the_game_config_for_every_account(tmp_path, registry):
    store, profile, saved, ids = saved_profile(tmp_path)
    Hub(store).submit(profile['id'], 'old')
    claimed = store.claim()
    claimed['snapshot'].pop('account_plans')
    executed = []
    adapter = NativeAdapter(store, lambda *_: SimpleNamespace(focus=Mock(), check=lambda: None, close=Mock(),
                                                              evidence=Mock(), deadline=1000.0),
                            lambda s, c, l: Engine(s, {}, executed), decision_wait=1, sleep=lambda _: None)
    execute_one(store, adapter, claimed, lambda: False)
    assert store.run(claimed['id'])['status'] == 'succeeded'
    assert executed == ['daily', 'pass', 'daily', 'pass']


def test_settings_api_refuses_while_a_run_is_queued(tmp_path):
    from fastapi.testclient import TestClient

    from game_hub.app import create_app
    store, profile, saved, ids = saved_profile(tmp_path)
    client = TestClient(create_app(tmp_path / 'data', start_worker=False))
    url = f'/api/native/zzz/accounts/{ids[0]}/settings'
    response = client.put(url, json={'tasks': {'tasks': ['pass']}})
    assert response.status_code == 200 and response.json()['accounts'][0]['settings'] == {'tasks': {'tasks': ['pass']}}
    assert client.put(url, json={'tasks': {'game_path': 'x'}}).status_code >= 400
    Hub(store).submit(profile['id'], 'queued')
    assert client.put(url, json={}).status_code == 409


def test_without_saved_accounts_a_run_is_unchanged(tmp_path, monkeypatch):
    store = Store(tmp_path / 'data')
    exe = tmp_path / 'Fixture.exe'
    exe.write_bytes(b'isolated')
    profile = NativeCatalog(store, 'zzz').save(NativeConfig(game='zzz', game_path=str(exe), window_title='F',
                                                            tasks=['daily']))
    monkeypatch.setattr(accounts_module, 'write_login', Mock(side_effect=AssertionError('registry touched')))
    monkeypatch.setattr('game_hub.native.adapter.desktop_ready', lambda: (True, ''))
    run = Hub(store).submit(profile['id'], 'single')['run']
    assert [i['id'] for i in run['items']] == ['daily']
    claimed = store.claim()
    session = SimpleNamespace(focus=Mock(), check=lambda: None, close=Mock(), evidence=Mock(), deadline=1000.0)
    adapter = NativeAdapter(store, lambda *_: session, lambda *_: SimpleNamespace(execute=lambda t: '已确认'))
    execute_one(store, adapter, claimed, lambda: False)
    assert store.run(claimed['id'])['status'] == 'succeeded'


# ---- expired logins in the overview ---------------------------------------------------------------

def overview_expired(store):
    from fastapi.testclient import TestClient
    from game_hub.app import create_app
    with TestClient(create_app(store.directory, start_worker=False)) as client:
        return client.get('/api/overview').json()['expired_logins']


def test_overview_lists_enabled_expired_logins_until_saved_again_or_removed(tmp_path):
    store = Store(tmp_path / 'data')
    assert overview_expired(store) == []
    zzz, starrail = Accounts(store, 'zzz'), Accounts(store, 'starrail')
    a = zzz.add_current('10000001', {'MIHOYOSDK_ADL_PROD_CN_h1': [3, 'YQ==']}, '大号')
    b = zzz.add_current('10000002', {'MIHOYOSDK_ADL_PROD_CN_h1': [3, 'Yg==']}, '小号')
    c = starrail.add_current('10000003', {'MIHOYOSDK_ADL_PROD_CN_h1': [3, 'Yw==']}, '星铁号')
    assert overview_expired(store) == []
    for saved, account in ((zzz, b), (zzz, a), (starrail, c)):
        saved.record(account['id'], status='needs_login')
    expired = overview_expired(store)
    assert expired == [{'game': 'starrail', 'id': c['id'], 'name': '星铁号'},
                       {'game': 'zzz', 'id': a['id'], 'name': '大号'}, {'game': 'zzz', 'id': b['id'], 'name': '小号'}]
    assert all(set(item) == {'game', 'id', 'name'} for item in expired)
    # A disabled account is not listed.
    zzz.update([{'id': a['id'], 'name': '大号', 'enabled': False}, {'id': b['id'], 'name': '小号'}])
    assert [x['name'] for x in overview_expired(store)] == ['星铁号', '小号']
    # Saving the same UID again clears it; deleting removes it.
    zzz.add_current('10000002', {'MIHOYOSDK_ADL_PROD_CN_h1': [3, 'Yg==']}, '小号')
    starrail.delete(c['id'])
    assert overview_expired(store) == []
