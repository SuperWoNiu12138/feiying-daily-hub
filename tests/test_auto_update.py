"""Automatic update switch: off by default, downloads when newer, installs only while idle."""
from types import SimpleNamespace

import pytest

from game_hub import updater
from test_updater import github, install_root, key, release_zip  # noqa: F401  (fixture reuse)


class Settings:
    def __init__(self, runs=()):
        self.values, self._runs = {}, list(runs)

    def setting(self, name, default=None):
        return self.values.get(name, default)

    def set_setting(self, name, value):
        self.values[name] = value

    def runs(self, limit):
        return self._runs


@pytest.fixture
def clock(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(updater, '_now', lambda: now[0])
    updater._auto.update(ready_since=None, tried_at=None, defer_until=0.0)
    return now


def ready_release(key, tmp_path, monkeypatch):
    root, restarts = install_root(tmp_path, monkeypatch)
    archive = release_zip('1.1.0')
    monkeypatch.setattr(updater, '_client', lambda: github('1.1.0', archive, key))
    return root, restarts


def test_switch_is_off_by_default_and_then_nothing_happens(key, clock, tmp_path, monkeypatch):
    root, restarts = ready_release(key, tmp_path, monkeypatch)
    store = Settings()
    assert updater.auto_settings(store) == {'enabled': False, 'self_update': True, 'last': None}
    updater.auto_tick(store, root / 'data')
    assert updater.status()['latest'] is None and restarts == []


def test_enabled_downloads_then_installs_after_a_minute_of_idle(key, clock, tmp_path, monkeypatch):
    root, restarts = ready_release(key, tmp_path, monkeypatch)
    store = Settings([{'status': 'succeeded'}])
    updater.set_auto(store, True)
    updater.auto_tick(store, root / 'data')
    assert updater.status()['phase'] == 'ready'
    updater.auto_tick(store, root / 'data')
    clock[0] += 30
    updater.auto_tick(store, root / 'data')
    assert restarts == []
    clock[0] += 31
    updater.auto_tick(store, root / 'data')
    assert restarts == [root] and updater.status()['phase'] == 'restarting'
    assert store.values['auto_update'] == {'enabled': True, 'last': {'from': '1.0.0', 'to': '1.1.0'}}


@pytest.mark.parametrize('setup,reason', [
    (lambda s: s._runs.append({'status': 'running'}), '任务'),
    (lambda s: s.set_setting('autorun_pending', {'games': ['zzz']}), '开机自动执行'),
    (lambda s: s.set_setting('assist_control_zzz', {'enabled': True}), '装备实时辅助'),
    (lambda s: updater.defer_auto(), '未保存的修改'),
])
def test_never_installs_while_the_user_or_a_task_is_busy(key, clock, tmp_path, monkeypatch, setup, reason):
    root, restarts = ready_release(key, tmp_path, monkeypatch)
    store = Settings()
    updater.set_auto(store, True)
    updater.auto_tick(store, root / 'data')
    clock[0] += 5
    for _ in range(3):
        setup(store)  # the window renews its deferral every 20 s while edits are unsaved
        updater.auto_tick(store, root / 'data')
        clock[0] += 30
    assert restarts == [] and reason in updater.status()['message']


def test_failed_download_waits_for_the_next_check_instead_of_looping(key, clock, tmp_path, monkeypatch):
    root, _ = install_root(tmp_path, monkeypatch)
    archive = release_zip('1.1.0')
    monkeypatch.setattr(updater, '_client', lambda: github('1.1.0', archive, key, tamper_sum=True))
    store = Settings()
    updater.set_auto(store, True)
    calls = []
    real = updater.download
    monkeypatch.setattr(updater, 'download', lambda d, *a, **k: calls.append(d) or real(d, *a, **k))
    updater.auto_tick(store, root / 'data')
    assert updater.status()['phase'] == 'error' and '自动更新' in updater.status()['message']
    clock[0] += 60
    updater.auto_tick(store, root / 'data')
    assert len(calls) == 1
    clock[0] += updater.AUTO_CHECK_SECONDS
    updater.auto_tick(store, root / 'data')
    assert len(calls) == 2


def test_this_checkout_never_updates_itself(clock, tmp_path, monkeypatch):
    monkeypatch.setattr(updater, 'install_root', lambda: tmp_path)
    monkeypatch.setattr(updater, 'check', lambda **k: pytest.fail('a checkout must not check'))
    store = Settings()
    updater.set_auto(store, True)
    updater.auto_tick(store, tmp_path)
    assert updater.auto_settings(store)['self_update'] is False


def test_api_switch_and_defer(tmp_path):
    from fastapi.testclient import TestClient
    from game_hub.app import create_app
    with TestClient(create_app(tmp_path, start_worker=False)) as client:
        assert client.get('/api/update/auto').json()['enabled'] is False
        assert client.put('/api/update/auto', json={'enabled': True}).json()['enabled'] is True
        assert client.get('/api/update/auto').json()['enabled'] is True
        assert client.post('/api/update/defer').json() == {'ok': True}
