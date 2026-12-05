"""Optional start at Windows login, and the dailies it may queue once started that way.

Authorized by the user on 2026-10-28 as a switch of their own: a per-user login item (HKCU Run) runs
<install root>/autostart.cmd, which leaves a one-time marker in data/ and then calls client.cmd, so the
user's own no-UAC task is used when it is installed (otherwise Windows asks as usual). No scheduled task is
created or changed here. Only a start that consumes a fresh marker counts as a login start, and only that
start queues the chosen games, after a delay of the user's choice (AUTORUN_DELAY by default) they can cancel.

The daily schedule (user request 2026-10-29, also off by default) is the only other trigger: while the platform is
running at the saved time it starts the same cancellable countdown for the same games. A time missed by more than
SCHEDULE_GRACE (platform started later, PC asleep) is skipped for that day, games that already succeeded in today's
game day are left out, and it never starts the platform itself."""
import logging
import os
import re
import time
from pathlib import Path

RUN_KEY = r'Software\Microsoft\Windows\CurrentVersion\Run'
RUN_VALUE = 'FeiyingDailyHub'
SCRIPT = 'autostart.cmd'
MARKER = 'autostart.request'
AUTORUN_DELAY = 60
DELAY_RANGE = (10, 3600)  # seconds after the platform comes up at login
MARKER_MAX_AGE = 15 * 60  # a marker older than this is a login start that never reached the desktop
PENDING_MAX_LATE = 10 * 60  # a countdown missed by more than this (platform restarted later) is dropped
DAY_START_HOUR = 4  # the three games reset their dailies at 4:00, so a login at 2:00 still belongs to yesterday
GAME_ORDER = ('endfield', 'starrail', 'zzz')
SCHEDULE_GRACE = 5 * 60  # still run when the platform comes up (or the PC wakes) this soon after the time
DEFAULT_SCHEDULE_TIME = '05:00'

# cmd.exe reads batch files in the OEM code page: keep the script ASCII and every path relative to it.
# A login start comes up in the tray (--background), never over the user's desktop.
SCRIPT_BODY = '@echo off\r\necho login>"%~dp0data\\{marker}"\r\ncall "%~dp0client.cmd" --background\r\n'


def _root():
    from .paths import install_root
    return install_root()


def unsupported_reason(directory):
    """Why login start cannot be offered for this platform, or ''."""
    if os.name != 'nt':
        return '仅支持 Windows'
    root = _root()
    if Path(directory).resolve() != (root / 'data').resolve():
        return '使用自定义数据目录时不支持开机自启'
    if not (root / 'client.cmd').is_file():
        return '找不到 client.cmd，请从安装目录启动小助手'
    return ''


def command(root=None):
    root = Path(root or _root())
    conhost = Path(os.environ.get('WINDIR', r'C:\Windows')) / 'System32' / 'conhost.exe'
    return f'"{conhost}" --headless cmd.exe /c ""{root / SCRIPT}""'


def _read_value():
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            return winreg.QueryValueEx(key, RUN_VALUE)[0]
    except OSError:
        return None


def enabled():
    return os.name == 'nt' and _read_value() == command()


def stale_target():
    """The script a login item still names after it is gone (install moved or deleted), or ''."""
    if os.name != 'nt':
        return ''
    match = re.search(r'"([^"]+\\' + re.escape(SCRIPT) + ')"', _read_value() or '')
    return match[1] if match and not Path(match[1]).is_file() else ''


def set_enabled(on, directory):
    import winreg
    root = _root()
    script = root / SCRIPT
    if on:
        reason = unsupported_reason(directory)
        if reason:
            raise ValueError(reason)
        script.write_bytes(SCRIPT_BODY.format(marker=MARKER).encode('ascii'))
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.SetValueEx(key, RUN_VALUE, 0, winreg.REG_SZ, command(root))
    else:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, RUN_VALUE)
        except FileNotFoundError:
            pass
        script.unlink(missing_ok=True)
    return enabled()


def consume_marker(directory, now=None):
    """True once for a start that Windows login caused (see autostart.cmd); always removes the marker."""
    marker = Path(directory) / MARKER
    try:
        age = (time.time() if now is None else now) - marker.stat().st_mtime
    except FileNotFoundError:
        return False
    marker.unlink(missing_ok=True)
    if 0 <= age <= MARKER_MAX_AGE:
        return True
    _report_expired_marker(directory, age)
    return False


def _report_expired_marker(directory, age):
    """Windows login reached autostart.cmd but the desktop came up too late, usually because nobody answered the
    administrator prompt: nothing is queued, so leave a trace and tell the user why when auto-run was on."""
    from .preferences import load
    from .store import Store
    logging.warning('Login start marker expired (%d seconds old); auto-run skipped', age)
    if age < 0:
        return  # the clock moved: no claim about how late the start was
    store = Store(Path(directory))
    settings = autorun_settings(store)
    if settings['enabled'] and any(g in load(store)['games'] for g in settings['games']):
        store.notice('开机自动执行', f'开机超过 {MARKER_MAX_AGE // 60} 分钟才启动，没有自动执行。'
                     '未开启免确认启动时需点击管理员确认。', 'warning')


def autorun_settings(store):
    saved = store.setting('autorun') or {}
    games = [g for g in saved.get('games', []) if g in GAME_ORDER]
    delay = saved.get('delay')
    if not isinstance(delay, int) or not DELAY_RANGE[0] <= delay <= DELAY_RANGE[1]:
        delay = AUTORUN_DELAY  # saved before v1.0.18, or out of range
    schedule_time = saved.get('schedule_time')
    if not valid_time(schedule_time):
        schedule_time = DEFAULT_SCHEDULE_TIME  # absent before v1.0.34
    return {'enabled': bool(saved.get('enabled')), 'games': games, 'delay': delay,
            'once_per_day': bool(saved.get('once_per_day')),  # absent before v1.0.23: every login runs
            'schedule': bool(saved.get('schedule')), 'schedule_time': schedule_time}


def valid_time(value):
    if not isinstance(value, str) or len(value) != 5 or value[2] != ':':
        return False
    hour, minute = value[:2], value[3:]
    return hour.isdigit() and minute.isdigit() and int(hour) < 24 and int(minute) < 60


def scheduled_moment(schedule_time, now):
    """Today's (calendar day) timestamp of HH:MM in local time."""
    from datetime import datetime
    day = datetime.fromtimestamp(now)
    return day.replace(hour=int(schedule_time[:2]), minute=int(schedule_time[3:]), second=0, microsecond=0).timestamp()


def mark_saved_time(store, key, clock, now):
    """After saving a daily time: one already passed today starts tomorrow; one still ahead today runs today,
    even if an earlier save marked today done (a time picker saves the hour before the minute, e.g. 11:00 then
    11:10, and the passed 11:00 must not cancel today's 11:10)."""
    moment = scheduled_moment(clock, now)
    day = time.strftime('%Y-%m-%d', time.localtime(moment))
    if now > moment:
        store.set_setting(key, day)
    elif store.setting(key) == day:
        store.set_setting(key, None)


def next_time(store, key, clock, now=None):
    """When a daily time will fire next, as 今天 HH:MM / 明天 HH:MM."""
    now = time.time() if now is None else now
    moment = scheduled_moment(clock, now)
    day = time.strftime('%Y-%m-%d', time.localtime(moment))
    today = store.setting(key) != day and now <= moment + SCHEDULE_GRACE
    return ('今天 ' if today else '明天 ') + clock


def save_autorun(store, enabled, games, delay=None, once_per_day=None, schedule=None, schedule_time=None, now=None):
    if any(g not in GAME_ORDER for g in games) or len(set(games)) != len(games):
        raise ValueError('自动执行的游戏不在支持范围内')
    current = autorun_settings(store)
    if delay is None:
        delay = current['delay']
    if once_per_day is None:
        once_per_day = current['once_per_day']
    if not DELAY_RANGE[0] <= delay <= DELAY_RANGE[1]:
        raise ValueError(f'等待时间需在 {DELAY_RANGE[0]}–{DELAY_RANGE[1]} 秒之间')
    if schedule is None:
        schedule = current['schedule']
    if schedule_time is None:
        schedule_time = current['schedule_time']
    if not valid_time(schedule_time):
        raise ValueError('定时时间格式应为 HH:MM，例如 05:00')
    if schedule and (not current['schedule'] or schedule_time != current['schedule_time']):
        mark_saved_time(store, 'schedule_last_day', schedule_time, time.time() if now is None else now)
    store.set_setting('autorun', {'enabled': bool(enabled), 'games': [g for g in GAME_ORDER if g in games],
                                  'delay': int(delay), 'once_per_day': bool(once_per_day),
                                  'schedule': bool(schedule), 'schedule_time': schedule_time})
    return autorun_settings(store)


def game_day(moment):
    """The daily-reset day a moment belongs to, as YYYY-MM-DD in local time."""
    from datetime import datetime, timedelta
    return (datetime.fromtimestamp(moment) - timedelta(hours=DAY_START_HOUR)).strftime('%Y-%m-%d')


def chosen_games(store, settings):
    """The ticked games in 全部执行 order; a game the user took out of the window is not run automatically either."""
    from .preferences import load
    saved = load(store)
    return [g for g in saved['run_order'] if g in settings['games'] and g in saved['games']]


def arm(store, now=None):
    """Start the countdown for a login start when auto-run is on; returns the pending record or None."""
    settings = autorun_settings(store)
    games = chosen_games(store, settings)
    if not settings['enabled'] or not games:
        return None
    now = time.time() if now is None else now
    if settings['once_per_day'] and store.setting('autorun_last_day') == game_day(now):
        store.notice('开机自动执行', '今天已自动执行过，这次不执行')
        return None
    pending = {'deadline': now + settings['delay'], 'games': games}
    store.set_setting('autorun_pending', pending)
    from .hotkey import current, label
    names = dict(zip(GAME_ORDER, ('终末地', '崩铁', '绝区零')))
    store.notice('开机自动执行', f'{settings["delay"]} 秒后按顺序执行：' + ' → '.join(names[g] for g in games) +
                 f'。按 {label(current(store))} 可取消')
    return pending


def regular_daily(snapshot):
    """The whole saved daily list, not a single item, navigation, settlement, calibration or launch-only run."""
    return not any(snapshot.get(key) for key in ('selected_tasks', 'navigation_only', 'settlement_inspect',
                                                 'settlement_apply', 'battle_check', 'navigation_stage_ids',
                                                 'zzz_material_check', 'zzz_disc_check', 'launch_only'))


def succeeded_today(store, game, now):
    """A regular (not calibration or launch-only) run of this game succeeded in the current game day."""
    from datetime import datetime
    today = game_day(now)
    for run in store.runs(500):
        if run['game'] != game or run['status'] != 'succeeded':
            continue
        try:
            moment = datetime.fromisoformat(run['created_at']).timestamp()
        except (TypeError, ValueError):
            continue
        if game_day(moment) != today:
            continue
        if regular_daily(store.run(run['id'], internal=True)['snapshot']):
            return True
    return False


def schedule_tick(store, now=None):
    """Start the countdown once when today's scheduled time has just come; returns the pending record or None."""
    settings = autorun_settings(store)
    if not settings['schedule']:
        return None
    now = time.time() if now is None else now
    moment = scheduled_moment(settings['schedule_time'], now)
    if not moment <= now <= moment + SCHEDULE_GRACE:
        return None
    day = time.strftime('%Y-%m-%d', time.localtime(moment))
    if store.setting('schedule_last_day') == day:
        return None
    store.set_setting('schedule_last_day', day)  # one try per day, whatever happens next
    if pending(store):
        return None  # a login countdown is already about to queue the same games
    chosen = chosen_games(store, settings)
    games = [g for g in chosen if not succeeded_today(store, g, now)]
    names = dict(zip(GAME_ORDER, ('终末地', '崩铁', '绝区零')))
    if not games:
        if chosen:
            store.notice('定时执行', '今天勾选的游戏都已经成功执行过，这次定时跳过')
        return None
    record = {'deadline': now + AUTORUN_DELAY, 'games': games, 'source': 'schedule'}
    store.set_setting('autorun_pending', record)
    from .hotkey import current, label
    done = [names[g] for g in chosen if g not in games]
    store.notice('定时执行', f'{AUTORUN_DELAY} 秒后按顺序执行：' + ' → '.join(names[g] for g in games) +
                 ('（今天已成功：' + '、'.join(done) + '，跳过）' if done else '') +
                 f'。按 {label(current(store))} 可取消')
    return record


def pending(store):
    return store.setting('autorun_pending') or None


def cancel(store):
    was = pending(store)
    store.set_setting('autorun_pending', None)
    return bool(was)


def fire(hub, now=None):
    """Queue the games in the order the countdown announced once it has passed; skips games that are not ready."""
    store = hub.store
    record = pending(store)
    if not record:
        return []
    now = time.time() if now is None else now
    if now < record['deadline']:
        return None
    store.set_setting('autorun_pending', None)
    if now - record['deadline'] > PENDING_MAX_LATE:
        return []
    games = {g['id']: g for g in hub.games()}
    queued, skipped, run_ids = [], [], []
    stamp = time.strftime('%Y%m%d', time.localtime(record['deadline']))
    for game in record['games']:
        profiles = games.get(game, {}).get('profiles') or []
        if not profiles:
            skipped.append(game)
            continue
        try:
            prefix = 'schedule' if record.get('source') == 'schedule' else 'autorun'
            result = hub.submit(profiles[0]['id'], request_key=f'{prefix}-{stamp}-{int(record["deadline"])}-{game}')
            if isinstance(result, dict) and result.get('run'):
                run_ids.append(result['run']['id'])
            queued.append(games[game].get('short') or game)
        except ValueError:
            skipped.append(game)
    title = '定时执行' if record.get('source') == 'schedule' else '开机自动执行'
    from .power import watch
    watch(store, run_ids)  # their end may shut the PC down (power.settings after_auto)
    if queued:
        if record.get('source') != 'schedule':
            # Only a countdown that queued something uses up the day; a cancelled one leaves the next login free.
            store.set_setting('autorun_last_day', game_day(record['deadline']))
        store.notice(title, '已按顺序加入队列：' + ' → '.join(queued) +
                     ('；未就绪已跳过：' + '、'.join(skipped) if skipped else ''))
    elif skipped:
        store.notice(title, '所选游戏都未就绪，没有加入任务', 'warning')
    return queued
