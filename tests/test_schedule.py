"""Daily schedule: runs only while the platform is up at the time, skips a missed day and games already done today."""
import time

import pytest
from fastapi.testclient import TestClient

from game_hub import autostart
from game_hub.app import create_app
from game_hub.hotkey import stop_all
from game_hub.store import Store
from test_autostart import Hub


def at(hour, minute=0, day=29):
    return time.mktime((2026, 10, day, hour, minute, 0, 0, 0, -1))


def scheduled(tmp_path, games=('starrail', 'zzz'), clock='05:00', saved_at=None):
    store = Store(tmp_path)
    autostart.save_autorun(store, False, list(games), schedule=True, schedule_time=clock,
                           now=at(4) if saved_at is None else saved_at)
    return store


def test_the_time_starts_one_cancellable_countdown_for_the_chosen_games(tmp_path):
    store = scheduled(tmp_path)
    assert autostart.schedule_tick(store, now=at(4, 59)) is None          # not yet
    pending = autostart.schedule_tick(store, now=at(5, 0) + 1)
    assert pending == {'deadline': at(5) + 1 + autostart.AUTORUN_DELAY, 'games': ['starrail', 'zzz'], 'source': 'schedule'}
    assert autostart.schedule_tick(store, now=at(5, 1)) is None           # once a day
    hub = Hub(store)
    assert autostart.fire(hub, now=pending['deadline']) == ['崩铁', '绝区零']
    assert hub.submitted == ['p-sr', 'p-zzz']
    # A scheduled run does not use up the login auto-run's once-a-day.
    assert store.setting('autorun_last_day') is None
    notes = [n['title'] for n in store.notifications(after=0)['items']]
    assert notes == ['定时执行', '定时执行']
    assert autostart.schedule_tick(store, now=at(5, 0, day=30) + 30)       # the next day again


def test_within_five_minutes_still_runs_but_later_is_skipped_that_day(tmp_path):
    store = scheduled(tmp_path)
    assert autostart.schedule_tick(store, now=at(5, 4))                   # platform started 05:04
    store = scheduled(tmp_path / 'late')
    assert autostart.schedule_tick(store, now=at(5, 6)) is None           # started 05:06 or woke late
    assert autostart.pending(store) is None


def test_a_time_already_past_when_saved_starts_tomorrow(tmp_path):
    store = scheduled(tmp_path, clock='05:00', saved_at=at(5, 2))
    assert autostart.schedule_tick(store, now=at(5, 3)) is None
    assert autostart.schedule_tick(store, now=at(5, 0, day=30))


def test_games_that_already_succeeded_today_are_left_out(tmp_path, monkeypatch):
    store = scheduled(tmp_path)
    monkeypatch.setattr(autostart, 'succeeded_today', lambda s, game, now: game == 'starrail')
    assert autostart.schedule_tick(store, now=at(5))['games'] == ['zzz']
    assert '今天已成功：崩铁' in store.notifications(after=0)['items'][-1]['message']
    store = scheduled(tmp_path / 'all')
    monkeypatch.setattr(autostart, 'succeeded_today', lambda s, game, now: True)
    assert autostart.schedule_tick(store, now=at(5)) is None
    assert '都已经成功执行过' in store.notifications(after=0)['items'][-1]['message']


def test_succeeded_today_counts_only_regular_runs_of_this_game_day(tmp_path):
    store = Store(tmp_path)
    profile = {'id': 'p-zzz', 'game': 'zzz', 'name': 'x', 'tasks': [{'id': 'daily', 'name': 'daily', 'label': 'd'}]}
    run, _ = store.submit(profile, {'engine': 'native'}, None)
    probe, _ = store.submit({**profile, 'id': 'p-zzz-2'}, {'engine': 'native', 'selected_tasks': ['daily']}, None)
    with store.connect() as db:
        db.execute("UPDATE runs SET status='succeeded' WHERE id=?", (probe['id'],))
    now = time.time()
    assert not autostart.succeeded_today(store, 'zzz', now)               # only a one-item check succeeded
    with store.connect() as db:
        db.execute("UPDATE runs SET status='succeeded' WHERE id=?", (run['id'],))
    assert autostart.succeeded_today(store, 'zzz', now)
    assert not autostart.succeeded_today(store, 'starrail', now)
    assert not autostart.succeeded_today(store, 'zzz', now + 2 * 86400)  # a later game day


def test_off_or_pending_login_countdown_queues_nothing_extra(tmp_path):
    store = Store(tmp_path)
    autostart.save_autorun(store, True, ['zzz'])
    assert autostart.schedule_tick(store, now=at(5)) is None
    autostart.save_autorun(store, True, ['zzz'], schedule=True, schedule_time='05:00', now=at(4))
    autostart.arm(store, now=at(5))
    assert autostart.schedule_tick(store, now=at(5, 1)) is None
    assert autostart.pending(store).get('source') is None
    with pytest.raises(ValueError, match='HH:MM'):
        autostart.save_autorun(store, True, ['zzz'], schedule=True, schedule_time='25:00')


def test_stop_hotkey_names_the_scheduled_countdown(tmp_path):
    store = scheduled(tmp_path)
    autostart.schedule_tick(store, now=at(5))
    assert stop_all(store) == ['定时执行倒计时'] and autostart.pending(store) is None


def test_api_keeps_schedule_when_other_choices_change(tmp_path):
    with TestClient(create_app(tmp_path / 'data', start_worker=False)) as client:
        saved = client.put('/api/autorun', json={'enabled': False, 'games': ['zzz'], 'schedule': True,
                                                 'schedule_time': '06:30'}).json()
        assert saved['schedule'] is True and saved['schedule_time'] == '06:30'
        kept = client.put('/api/autorun', json={'enabled': True, 'games': ['zzz', 'starrail']}).json()
        assert kept['schedule'] is True and kept['schedule_time'] == '06:30'
        assert client.put('/api/autorun', json={'enabled': True, 'games': [], 'schedule_time': '6:30'}).status_code == 422


def test_a_time_picker_saving_the_hour_first_does_not_skip_today(tmp_path):
    store = scheduled(tmp_path, clock='04:00', saved_at=at(3))
    autostart.save_autorun(store, False, ['zzz'], schedule_time='05:00', now=at(5, 2))   # hour picked: 05:00 passed
    autostart.save_autorun(store, False, ['zzz'], schedule_time='05:10', now=at(5, 2))   # then the minute
    assert autostart.next_time(store, 'schedule_last_day', '05:10', now=at(5, 2)) == '今天 05:10'
    assert autostart.schedule_tick(store, now=at(5, 10))
