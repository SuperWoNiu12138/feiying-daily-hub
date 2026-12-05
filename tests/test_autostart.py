"""Start at Windows login (a user switch) and the dailies only such a start queues."""
import sys
import time
import types
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient

from game_hub import autostart, preferences
from game_hub.app import create_app
from game_hub.hotkey import stop_all
from game_hub.store import Store


@pytest.fixture
def registry(monkeypatch, tmp_path):
    values = {}

    @contextmanager
    def key(*_):
        yield None

    def query(_, name):
        if name not in values:
            raise FileNotFoundError(name)
        return values[name], 1

    def delete(_, name):
        if name not in values:
            raise FileNotFoundError(name)
        del values[name]
    fake = types.SimpleNamespace(HKEY_CURRENT_USER=1, KEY_SET_VALUE=2, REG_SZ=1, OpenKey=key, CreateKey=key,
                                 QueryValueEx=query, SetValueEx=lambda _, name, __, ___, value: values.__setitem__(name, value),
                                 DeleteValue=delete)
    monkeypatch.setitem(sys.modules, 'winreg', fake)
    monkeypatch.setattr(autostart.os, 'name', 'nt')
    root = tmp_path / 'install'
    (root / 'data').mkdir(parents=True)
    (root / 'client.cmd').write_text('@echo off\r\n')
    monkeypatch.setattr(autostart, '_root', lambda: root)
    return values, root


def test_switch_writes_an_ascii_script_beside_client_and_one_login_item(registry):
    values, root = registry
    assert autostart.set_enabled(True, root / 'data') is True
    script = (root / autostart.SCRIPT).read_bytes()
    assert script.isascii() and b'%~dp0client.cmd" --background' in script and b'autostart.request' in script
    assert values == {autostart.RUN_VALUE: autostart.command(root)}
    assert autostart.set_enabled(False, root / 'data') is False
    assert values == {} and not (root / autostart.SCRIPT).exists()
    assert autostart.set_enabled(False, root / 'data') is False  # turning it off twice is harmless


def test_login_item_whose_script_is_gone_is_stale(registry, tmp_path):
    values, root = registry
    assert autostart.stale_target() == ''  # no login item
    autostart.set_enabled(True, root / 'data')
    assert autostart.stale_target() == ''  # this install's own, intact
    old = tmp_path / 'deleted folder'
    values[autostart.RUN_VALUE] = autostart.command(old)
    assert autostart.enabled() is False and autostart.stale_target() == str(old / autostart.SCRIPT)
    assert autostart.set_enabled(True, root / 'data') is True and autostart.stale_target() == ''  # replaced
    (root / autostart.SCRIPT).unlink()
    assert autostart.stale_target() == str(root / autostart.SCRIPT)
    values[autostart.RUN_VALUE] = autostart.command(old)
    assert autostart.set_enabled(False, root / 'data') is False and autostart.stale_target() == ''  # removed


def test_login_item_of_another_install_or_unknown_form_is_not_stale(registry, tmp_path):
    values, _ = registry
    other = tmp_path / 'other'
    other.mkdir()
    (other / autostart.SCRIPT).write_text('@echo off\r\n')
    values[autostart.RUN_VALUE] = autostart.command(other)
    assert autostart.enabled() is False and autostart.stale_target() == ''
    values[autostart.RUN_VALUE] = 'something else entirely'
    assert autostart.stale_target() == ''


def test_api_reports_and_clears_a_stale_login_item(registry, tmp_path):
    values, root = registry
    old = tmp_path / 'deleted'
    values[autostart.RUN_VALUE] = autostart.command(old)
    with TestClient(create_app(root / 'data', start_worker=False)) as client:
        status = client.get('/api/autostart').json()
        assert status['enabled'] is False and status['stale'] == str(old / autostart.SCRIPT)
        assert client.post('/api/autostart', json={'enabled': True}).json() == {'enabled': True, 'stale': ''}
        assert client.get('/api/autostart').json()['stale'] == ''


def test_custom_data_folder_cannot_start_at_login(registry, tmp_path):
    _, root = registry
    with pytest.raises(ValueError, match='自定义数据目录'):
        autostart.set_enabled(True, tmp_path / 'elsewhere')


def test_only_a_fresh_marker_is_a_login_start_and_it_is_used_once(tmp_path):
    marker = tmp_path / autostart.MARKER
    marker.write_text('login')
    assert autostart.consume_marker(tmp_path, now=marker.stat().st_mtime + 30) is True
    assert not marker.exists() and autostart.consume_marker(tmp_path) is False
    marker.write_text('login')
    assert autostart.consume_marker(tmp_path, now=marker.stat().st_mtime + autostart.MARKER_MAX_AGE + 1) is False


def test_an_expired_marker_is_logged_and_tells_the_user_why_nothing_ran(tmp_path, caplog):
    store = Store(tmp_path)
    autostart.save_autorun(store, True, ['zzz'])
    marker = tmp_path / autostart.MARKER
    marker.write_text('login')
    with caplog.at_level('WARNING'):
        assert autostart.consume_marker(tmp_path, now=marker.stat().st_mtime + autostart.MARKER_MAX_AGE + 1) is False
    assert not marker.exists() and 'marker expired' in caplog.text
    assert autostart.pending(store) is None
    item = store.notifications(after=0)['items'][-1]
    assert item['level'] == 'warning' and '没有自动执行' in item['message'] and '管理员确认' in item['message']


def test_an_expired_marker_stays_quiet_when_auto_run_would_not_have_run(tmp_path, caplog):
    store = Store(tmp_path)
    before = len(store.notifications(after=0)['items'])
    marker = tmp_path / autostart.MARKER
    for settings in (None, (True, []), (False, ['zzz'])):
        if settings:
            autostart.save_autorun(store, *settings)
        marker.write_text('login')
        with caplog.at_level('WARNING'):
            autostart.consume_marker(tmp_path, now=marker.stat().st_mtime + autostart.MARKER_MAX_AGE + 1)
    assert caplog.text.count('marker expired') == 3
    assert len(store.notifications(after=0)['items']) == before


def test_a_marker_from_a_clock_set_back_is_only_logged(tmp_path, caplog):
    store = Store(tmp_path)
    autostart.save_autorun(store, True, ['zzz'])
    before = len(store.notifications(after=0)['items'])
    marker = tmp_path / autostart.MARKER
    marker.write_text('login')
    with caplog.at_level('WARNING'):
        assert autostart.consume_marker(tmp_path, now=marker.stat().st_mtime - 60) is False
    assert 'marker expired' in caplog.text and len(store.notifications(after=0)['items']) == before


class Hub:
    def __init__(self, store, ready=('endfield', 'starrail', 'zzz')):
        self.store, self.submitted = store, []
        self.ready = ready

    def games(self):
        ids = {'endfield': 'endfield:current', 'starrail': 'p-sr', 'zzz': 'p-zzz'}
        short = {'endfield': '终末地', 'starrail': '崩铁', 'zzz': '绝区零'}
        return [{'id': g, 'short': short[g], 'profiles': [{'id': ids[g]}] if g in self.ready else []}
                for g in ('endfield', 'starrail', 'zzz')]

    def submit(self, profile_id, request_key=None):
        self.submitted.append(profile_id)


def test_login_start_queues_the_chosen_games_in_order_after_the_countdown(tmp_path):
    store = Store(tmp_path)
    autostart.save_autorun(store, True, ['zzz', 'starrail'])
    pending = autostart.arm(store, now=1000)
    assert pending == {'deadline': 1000 + autostart.AUTORUN_DELAY, 'games': ['starrail', 'zzz']}
    hub = Hub(store)
    assert autostart.fire(hub, now=1010) is None and hub.submitted == []  # still counting down
    assert autostart.fire(hub, now=1000 + autostart.AUTORUN_DELAY) == ['崩铁', '绝区零']
    assert hub.submitted == ['p-sr', 'p-zzz'] and autostart.pending(store) is None


def test_login_start_follows_the_saved_run_order_and_keeps_what_the_countdown_announced(tmp_path):
    store = Store(tmp_path)
    autostart.save_autorun(store, True, ['endfield', 'starrail', 'zzz'])
    preferences.save(store, run_order=['zzz', 'endfield', 'starrail'], games=['endfield', 'zzz'])
    assert autostart.autorun_settings(store)['games'] == ['endfield', 'starrail', 'zzz']  # only which games, as before
    assert autostart.arm(store, now=1000)['games'] == ['zzz', 'endfield']
    assert '绝区零 → 终末地' in store.notifications(after=0)['items'][-1]['message']
    preferences.save(store, run_order=['endfield', 'starrail', 'zzz'])  # dragged during the countdown
    hub = Hub(store)
    assert autostart.fire(hub, now=1000 + autostart.AUTORUN_DELAY) == ['绝区零', '终末地']
    assert hub.submitted == ['p-zzz', 'endfield:current']


def test_the_schedule_follows_the_saved_run_order(tmp_path):
    store = Store(tmp_path)
    moment = autostart.scheduled_moment('05:00', 2_000_000_000)
    autostart.save_autorun(store, False, ['endfield', 'zzz'], schedule=True, schedule_time='05:00', now=moment - 60)
    preferences.save(store, run_order=['starrail', 'zzz', 'endfield'])
    assert autostart.schedule_tick(store, now=moment + 1)['games'] == ['zzz', 'endfield']
    hub = Hub(store)
    assert autostart.fire(hub, now=moment + 1 + autostart.AUTORUN_DELAY) == ['绝区零', '终末地']
    assert hub.submitted == ['p-zzz', 'endfield:current']


def test_the_countdown_uses_the_saved_delay_and_old_settings_keep_the_default(tmp_path):
    store = Store(tmp_path)
    store.set_setting('autorun', {'enabled': True, 'games': ['zzz']})  # saved by v1.0.16/17, no delay yet
    assert autostart.arm(store, now=0)['deadline'] == autostart.AUTORUN_DELAY
    autostart.save_autorun(store, True, ['zzz'], 600)
    assert autostart.arm(store, now=0)['deadline'] == 600
    assert '600 秒后' in store.notifications(after=0)['items'][-1]['message']
    with pytest.raises(ValueError, match='秒'):
        autostart.save_autorun(store, True, ['zzz'], 5)


def test_once_per_day_skips_later_logins_until_the_4am_reset(tmp_path):
    store = Store(tmp_path)
    autostart.save_autorun(store, True, ['zzz'], once_per_day=True)
    hub = Hub(store)
    morning = time.mktime((2026, 10, 28, 9, 0, 0, 0, 0, -1))
    autostart.arm(store, now=morning)
    assert stop_all(store) == ['开机自动执行倒计时']  # a cancelled countdown does not use up the day
    autostart.arm(store, now=morning + 600)
    assert autostart.fire(hub, now=morning + 600 + autostart.AUTORUN_DELAY) == ['绝区零']
    for later in (morning + 6 * 3600, morning + 18 * 3600):  # 15:00 and 03:00 next night: same game day
        assert autostart.arm(store, now=later) is None and autostart.pending(store) is None
    assert '今天已自动执行' in store.notifications(after=0)['items'][-1]['message']
    assert autostart.arm(store, now=morning + 19 * 3600 + 60)  # 04:01 the next day
    # Without the switch every login runs, as before.
    autostart.cancel(store)
    autostart.save_autorun(store, True, ['zzz'], once_per_day=False)
    assert autostart.arm(store, now=morning + 3600)


def test_off_cancelled_late_or_unready_runs_queue_nothing(tmp_path):
    store = Store(tmp_path)
    assert autostart.arm(store) is None  # auto-run off: a login start only opens the tray
    autostart.save_autorun(store, True, ['starrail'])
    autostart.arm(store, now=0)
    assert stop_all(store) == ['开机自动执行倒计时'] and autostart.pending(store) is None
    autostart.arm(store, now=0)
    hub = Hub(store)
    assert autostart.fire(hub, now=autostart.AUTORUN_DELAY + autostart.PENDING_MAX_LATE + 1) == []
    autostart.arm(store, now=0)
    hub = Hub(store, ready=())
    assert autostart.fire(hub, now=autostart.AUTORUN_DELAY) == [] and hub.submitted == []


def test_api_saves_auto_run_choice_and_cancels(tmp_path):
    with TestClient(create_app(tmp_path / 'data', start_worker=False)) as client:
        saved = client.put('/api/autorun', json={'enabled': True, 'games': ['zzz', 'endfield']}).json()
        assert saved == {'enabled': True, 'games': ['endfield', 'zzz'], 'delay': autostart.AUTORUN_DELAY,
                         'once_per_day': False, 'schedule': False, 'schedule_time': '05:00', 'schedule_next': None}
        assert client.get('/api/autostart').json()['autorun'] == saved
        assert client.put('/api/autorun', json={'enabled': True, 'games': ['genshin']}).status_code == 422
        # The wait after login and once-a-day are the user's choices; changing the games later keeps them.
        assert client.put('/api/autorun', json={'enabled': True, 'games': ['zzz'], 'delay': 300}).json()['delay'] == 300
        assert client.put('/api/autorun', json={'enabled': True, 'games': ['zzz'], 'once_per_day': True}).json()['once_per_day']
        kept = client.put('/api/autorun', json={'enabled': True, 'games': ['endfield', 'zzz']}).json()
        assert kept['delay'] == 300 and kept['once_per_day'] is True
        assert client.get('/api/autostart').json()['delay_seconds'] == 300
        for bad in (5, 3601):
            assert client.put('/api/autorun', json={'enabled': True, 'games': [], 'delay': bad}).status_code == 422
        store = Store(tmp_path / 'data')
        autostart.arm(store)
        assert client.get('/api/overview').json()['autorun_pending']['games'] == ['endfield', 'zzz']
        assert client.post('/api/autorun/cancel').json() == {'cancelled': True}
        assert client.get('/api/overview').json()['autorun_pending'] is None
