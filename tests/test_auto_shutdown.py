"""Automatic shutdown: after the runs an auto-run queued, or at a daily time; always a cancellable countdown."""
import time

from fastapi.testclient import TestClient

from game_hub import autostart, power
from game_hub.app import create_app
from game_hub.hotkey import stop_all
from game_hub.store import Store


def at(hour, minute=0, day=30):
    return time.mktime((2026, 10, day, hour, minute, 0, 0, 0, -1))


def queued_run(store, profile_id='p-zzz', game='zzz'):
    profile = {'id': profile_id, 'game': game, 'name': profile_id, 'tasks': [{'id': 'daily', 'name': 'daily', 'label': 'd'}]}
    run, _ = store.submit(profile, {'engine': 'native'}, None)
    return run['id']


def finish(store, run_id, status='succeeded'):
    with store.connect() as db:
        db.execute('UPDATE runs SET status=? WHERE id=?', (status, run_id))


class Recorder:
    def __init__(self):
        self.calls = 0

    def __call__(self):
        self.calls += 1


def test_shutdown_follows_only_the_runs_an_auto_run_queued(tmp_path):
    store = Store(tmp_path)
    power.save(store, after_auto=True)
    first, second = queued_run(store), queued_run(store, 'p-sr', 'starrail')
    power.watch(store, [first, second])
    off = Recorder()
    assert power.tick(store, now=100, shutdown=off) is None and power.pending(store) is None
    finish(store, first)
    assert power.tick(store, now=101, shutdown=off) is None and power.pending(store) is None
    finish(store, second, 'needs_attention')               # success or not, the batch has ended
    power.tick(store, now=102, shutdown=off)
    assert power.pending(store) == {'deadline': 102 + power.COUNTDOWN, 'reason': 'after_auto'}
    assert '60 秒后关机' in store.notifications(after=0)['items'][-1]['message']
    assert power.tick(store, now=150, shutdown=off) is None and off.calls == 0
    assert power.tick(store, now=102 + power.COUNTDOWN, shutdown=off) == 'shutdown' and off.calls == 1
    assert power.pending(store) is None


def test_manual_runs_and_a_switched_off_option_never_shut_down(tmp_path):
    store = Store(tmp_path)
    run = queued_run(store)
    power.watch(store, [run])                               # option off: nothing is remembered
    finish(store, run)
    off = Recorder()
    for second in range(0, 200, 10):
        power.tick(store, now=second, shutdown=off)
    assert off.calls == 0 and power.pending(store) is None


def test_cancel_and_the_stop_hotkey_drop_the_countdown(tmp_path):
    store = Store(tmp_path)
    power.save(store, after_auto=True)
    power.watch(store, ['missing-run'])
    power.tick(store, now=0, shutdown=Recorder())
    assert power.pending(store)
    assert stop_all(store) == ['自动关机'] and power.pending(store) is None
    power.watch(store, ['missing-run'])
    assert power.cancel(store) is True and power.cancel(store) is False


def test_a_new_run_during_the_countdown_cancels_the_shutdown(tmp_path):
    store = Store(tmp_path)
    power.save(store, after_auto=True)
    power.watch(store, ['missing-run'])
    off = Recorder()
    power.tick(store, now=0, shutdown=off)
    queued_run(store)
    assert power.tick(store, now=power.COUNTDOWN, shutdown=off) is None and off.calls == 0
    assert '这次不关机' in store.notifications(after=0)['items'][-1]['message']


def test_scheduled_shutdown_waits_for_the_queue_then_counts_down(tmp_path):
    store = Store(tmp_path)
    power.save(store, schedule=True, clock='02:00', now=at(1))
    run = queued_run(store)
    off = Recorder()
    assert power.tick(store, now=at(1, 59), shutdown=off) is None and power.pending(store) is None
    power.tick(store, now=at(2), shutdown=off)
    assert power.pending(store) is None                     # still busy: waiting
    assert '等全部跑完' in store.notifications(after=0)['items'][-1]['message']
    finish(store, run)
    power.tick(store, now=at(2, 30), shutdown=off)
    assert power.pending(store)['reason'] == 'schedule'
    assert power.tick(store, now=at(2, 31), shutdown=off) == 'shutdown'
    power.tick(store, now=at(2, 2), shutdown=off)           # once a day
    assert power.pending(store) is None


def test_scheduled_shutdown_gives_up_after_two_hours_or_when_missed(tmp_path):
    store = Store(tmp_path)
    power.save(store, schedule=True, clock='02:00', now=at(1))
    queued_run(store)
    off = Recorder()
    power.tick(store, now=at(2), shutdown=off)
    power.tick(store, now=at(4, 1), shutdown=off)
    assert store.setting('shutdown_waiting') is None and off.calls == 0
    assert '2 小时' in store.notifications(after=0)['items'][-1]['message']
    late = Store(tmp_path / 'late')
    power.save(late, schedule=True, clock='02:00', now=at(1))
    power.tick(late, now=at(2, 6), shutdown=off)            # platform came up 6 minutes late
    assert late.setting('shutdown_waiting') is None and power.pending(late) is None


def test_a_time_already_past_when_saved_starts_tomorrow(tmp_path):
    store = Store(tmp_path)
    power.save(store, schedule=True, clock='02:00', now=at(2, 3))
    power.tick(store, now=at(2, 4), shutdown=Recorder())
    assert power.pending(store) is None
    power.tick(store, now=at(2, 0, day=31), shutdown=Recorder())
    assert power.pending(store)


def test_auto_run_remembers_the_runs_it_queued(tmp_path):
    store = Store(tmp_path)
    power.save(store, after_auto=True)
    autostart.save_autorun(store, True, ['zzz'])
    autostart.arm(store, now=0)

    class Hub:
        def __init__(self):
            self.store = store

        def games(self):
            return [{'id': 'zzz', 'short': '绝区零', 'profiles': [{'id': 'p-zzz'}]}]

        def submit(self, profile_id, request_key=None):
            return {'run': {'id': 'run-1'}, 'deduplicated': False}
    autostart.fire(Hub(), now=autostart.AUTORUN_DELAY)
    assert store.setting('auto_batch') == {'runs': ['run-1']}


def test_api_saves_power_choices_and_cancels(tmp_path):
    with TestClient(create_app(tmp_path / 'data', start_worker=False)) as client:
        assert client.get('/api/power').json() == {'after_auto': False, 'schedule': False, 'time': '02:00', 'next': None}
        saved = client.put('/api/power', json={'after_auto': True}).json()
        assert saved == {'after_auto': True, 'schedule': False, 'time': '02:00', 'next': None}
        armed = client.put('/api/power', json={'schedule': True, 'time': '23:30'}).json()
        assert {k: armed[k] for k in ('after_auto', 'schedule', 'time')} == {'after_auto': True, 'schedule': True, 'time': '23:30'}
        assert armed['next'] in ('今天 23:30', '明天 23:30')
        assert client.put('/api/power', json={'time': '7:00'}).status_code == 422
        assert client.post('/api/power/cancel').json() == {'cancelled': False}
        assert client.get('/api/overview').json()['shutdown_pending'] is None


def test_a_time_picker_saving_the_hour_first_does_not_cancel_today(tmp_path):
    """Picking 11:10 at 11:05 saves 11:00 (already passed) and then 11:10: today must still shut down at 11:10."""
    store = Store(tmp_path)
    power.save(store, schedule=True, clock='02:00', now=at(1))
    power.save(store, clock='11:00', now=at(11, 5))
    assert autostart.next_time(store, 'shutdown_last_day', '11:00', now=at(11, 5) + 400) == '明天 11:00'
    power.save(store, clock='11:10', now=at(11, 5))
    assert autostart.next_time(store, 'shutdown_last_day', '11:10', now=at(11, 5)) == '今天 11:10'
    off = Recorder()
    power.tick(store, now=at(11, 10), shutdown=off)
    assert power.pending(store)['reason'] == 'schedule'
    assert power.tick(store, now=at(11, 11), shutdown=off) == 'shutdown'
