"""Shutting the PC down after unattended dailies or at a daily time (user request 2026-10-29, both off by default).

After auto-run: only the runs a login start or the daily schedule queued (autostart.fire) count; once all of them
have ended, whatever their result, the PC shuts down after a COUNTDOWN the user can cancel. Runs started by hand
never shut the PC down. Scheduled shutdown: at the saved HH:MM (missed by more than SCHEDULE_GRACE: skipped that
day) it waits for an idle queue for at most QUEUE_WAIT, then counts down. The shutdown itself is Windows' ordinary
one, never forced, so an application with unsaved work can still stop it. Never sleep, hibernate or wake the PC."""
import subprocess
import time

from .autostart import SCHEDULE_GRACE, mark_saved_time, scheduled_moment, valid_time

COUNTDOWN = 60
QUEUE_WAIT = 2 * 3600
DEFAULT_TIME = '02:00'
ACTIVE = ('queued', 'running', 'cancelling')
REASONS = {'after_auto': '自动执行已跑完', 'schedule': '到了定时关机时间'}


def settings(store):
    saved = store.setting('power') or {}
    clock = saved.get('time')
    return {'after_auto': bool(saved.get('after_auto')), 'schedule': bool(saved.get('schedule')),
            'time': clock if valid_time(clock) else DEFAULT_TIME}


def save(store, after_auto=None, schedule=None, clock=None, now=None):
    current = settings(store)
    if clock is not None and not valid_time(clock):
        raise ValueError('关机时间格式应为 HH:MM，例如 02:00')
    updated = {'after_auto': current['after_auto'] if after_auto is None else bool(after_auto),
               'schedule': current['schedule'] if schedule is None else bool(schedule),
               'time': current['time'] if clock is None else clock}
    if updated['schedule'] and (not current['schedule'] or updated['time'] != current['time']):
        mark_saved_time(store, 'shutdown_last_day', updated['time'], time.time() if now is None else now)
    if not updated['after_auto']:
        store.set_setting('auto_batch', None)
    if not updated['after_auto'] and not updated['schedule']:
        cancel(store)
    store.set_setting('power', updated)
    return settings(store)


def pending(store):
    return store.setting('shutdown_pending') or None


def cancel(store):
    """Drop a running countdown and anything waiting to start one; True if something was dropped."""
    dropped = bool(pending(store) or store.setting('shutdown_waiting') or store.setting('auto_batch'))
    for key in ('shutdown_pending', 'shutdown_waiting', 'auto_batch'):
        store.set_setting(key, None)
    return dropped


def watch(store, run_ids):
    """Remember the runs an auto-run just queued; their end may shut the PC down."""
    if run_ids and settings(store)['after_auto']:
        store.set_setting('auto_batch', {'runs': list(run_ids)})


def busy(store):
    from .autostart import pending as autorun_pending
    return bool(autorun_pending(store)) or any(run['status'] in ACTIVE for run in store.runs(200))


def shutdown_windows():
    subprocess.run(['shutdown', '/s', '/t', '0'], check=True, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


def tick(store, now=None, shutdown=shutdown_windows):
    """Called every second by the platform; returns 'shutdown' when it asked Windows to shut down."""
    now = time.time() if now is None else now
    current = settings(store)
    if current['schedule']:
        moment = scheduled_moment(current['time'], now)
        day = time.strftime('%Y-%m-%d', time.localtime(moment))
        if moment <= now <= moment + SCHEDULE_GRACE and store.setting('shutdown_last_day') != day:
            store.set_setting('shutdown_last_day', day)
            store.set_setting('shutdown_waiting', {'since': now, 'reason': 'schedule'})
            if busy(store):
                store.notice('定时关机', '有任务在执行，等全部跑完再关机（最多 2 小时）')
    batch = store.setting('auto_batch')
    if batch:
        runs = []
        for run_id in batch.get('runs', []):
            try:
                runs.append(store.run(run_id))
            except KeyError:
                continue
        if not current['after_auto']:
            store.set_setting('auto_batch', None)
        elif all(run['status'] not in ACTIVE for run in runs):
            store.set_setting('auto_batch', None)
            if not store.setting('shutdown_waiting'):
                store.set_setting('shutdown_waiting', {'since': now, 'reason': 'after_auto'})
    waiting = store.setting('shutdown_waiting')
    if waiting and not pending(store):
        if not busy(store):
            store.set_setting('shutdown_waiting', None)
            store.set_setting('shutdown_pending', {'deadline': now + COUNTDOWN, 'reason': waiting['reason']})
            from .hotkey import current as hotkey, label
            store.notice('自动关机', f'{REASONS[waiting["reason"]]}，{COUNTDOWN} 秒后关机。按 '
                         f'{label(hotkey(store))} 可取消')
        elif now - waiting['since'] > QUEUE_WAIT:
            store.set_setting('shutdown_waiting', None)
            store.notice('自动关机', '等了 2 小时任务还没跑完，这次不关机', 'warning')
    record = pending(store)
    if record and now >= record['deadline']:
        store.set_setting('shutdown_pending', None)
        if busy(store):
            store.notice('自动关机', '倒计时期间有新任务开始，这次不关机')
            return None
        store.notice('自动关机', '正在关机')
        shutdown()
        return 'shutdown'
    return None
