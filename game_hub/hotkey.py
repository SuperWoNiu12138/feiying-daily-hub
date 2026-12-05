"""Global stop hotkey (default Ctrl+Alt+S, user-configurable): stop every queued or running task, even
while the game holds the foreground. The elevated desktop process registers it, so it also fires over an
elevated game window. A combination must include Ctrl or Alt: the platform itself presses plain keys
(F, F2, Esc...) in games, and a plain-key hotkey would swallow them or stop the task it is running."""
import ctypes
import logging
import threading
import time
from ctypes import wintypes

MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x0001, 0x0002, 0x0004, 0x0008, 0x4000
WM_HOTKEY = 0x0312
PM_REMOVE = 0x0001
HOTKEY_ID = 0x4859      # the listener's registration, unique within its thread
PROBE_ID = 0x485A       # short-lived availability check from the API thread
SETTING = 'stop_hotkey'
DEFAULT = {'ctrl': True, 'alt': True, 'shift': False, 'win': False, 'key': 'S'}
KEYS = {**{chr(c): c for c in range(ord('A'), ord('Z') + 1)}, **{str(d): 0x30 + d for d in range(10)},
        **{f'F{n}': 0x6F + n for n in range(1, 13)}, 'Pause': 0x13, 'End': 0x23}
# Kept for older imports; the live label comes from label(current(store)).
HOTKEY_LABEL = 'Ctrl+Alt+S'

_status_lock = threading.Lock()
_status = {'active': False, 'label': HOTKEY_LABEL, 'error': '桌面客户端未运行，快捷键未注册'}


def normalize(spec):
    """Validated {'ctrl','alt','shift','win','key'}; raises ValueError with a user-facing reason."""
    spec = {**{k: False for k in ('ctrl', 'alt', 'shift', 'win')}, **(spec or {})}
    key = str(spec.get('key') or '').strip()
    key = key.upper() if len(key) == 1 else key[:1].upper() + key[1:].lower() if key[:1] in 'fF' and key[1:].isdigit() else key
    if key not in KEYS:
        raise ValueError('只能使用字母 A–Z、数字 0–9、F1–F12、Pause 或 End')
    if not (spec['ctrl'] or spec['alt']):
        raise ValueError('快捷键需要包含 Ctrl 或 Alt，避免和游戏操作冲突')
    return {'ctrl': bool(spec['ctrl']), 'alt': bool(spec['alt']), 'shift': bool(spec['shift']),
            'win': bool(spec['win']), 'key': key}


def label(spec):
    names = [name for flag, name in (('ctrl', 'Ctrl'), ('alt', 'Alt'), ('shift', 'Shift'), ('win', 'Win')) if spec[flag]]
    return '+'.join(names + [spec['key']])


def _code(spec):
    modifiers = ((MOD_CONTROL if spec['ctrl'] else 0) | (MOD_ALT if spec['alt'] else 0)
                 | (MOD_SHIFT if spec['shift'] else 0) | (MOD_WIN if spec['win'] else 0))
    return modifiers | MOD_NOREPEAT, KEYS[spec['key']]


def current(store):
    try:
        return normalize(store.setting(SETTING) or DEFAULT)
    except ValueError:
        return dict(DEFAULT)


def status():
    with _status_lock:
        return dict(_status)


def _set_status(**values):
    with _status_lock:
        _status.update(values)


def available(spec):
    """Whether Windows lets us register the combination (another program may own it)."""
    user32 = ctypes.WinDLL('user32', use_last_error=True)
    modifiers, key = _code(spec)
    if not user32.RegisterHotKey(None, PROBE_ID, modifiers, key):
        return False
    user32.UnregisterHotKey(None, PROBE_ID)
    return True


def save(store, spec):
    spec = normalize(spec)
    if spec != current(store) and not available(spec):
        raise ValueError(f'{label(spec)} 已被其他程序占用，请换一个组合')
    store.set_setting(SETTING, spec)
    return spec


def stop_all(store):
    """Cancel queued and running runs; returns their profile names (empty when nothing was active)."""
    from .autostart import cancel, pending
    record = pending(store)
    title = '定时执行倒计时' if record and record.get('source') == 'schedule' else '开机自动执行倒计时'
    stopped = [title] if cancel(store) else []
    from .power import cancel as cancel_shutdown
    if cancel_shutdown(store):
        stopped.append('自动关机')
    for run in store.runs(20):
        if run['status'] in ('queued', 'running'):
            store.cancel(run['id'])
            stopped.append(run['profile_name'])
    return stopped


def listen(on_press, quitting, spec_source=lambda: DEFAULT):
    """Run on its own thread until `quitting` is set, re-registering when the saved combination changes."""
    user32 = ctypes.WinDLL('user32', use_last_error=True)
    message = wintypes.MSG()
    registered, wanted, next_read = None, None, 0.0
    try:
        while not quitting.is_set():
            if time.monotonic() >= next_read:
                # The saved combination is re-read about every two seconds, not on every poll.
                wanted, next_read = spec_source(), time.monotonic() + 2
            if wanted != registered:
                if registered is not None:
                    user32.UnregisterHotKey(None, HOTKEY_ID)
                    registered = None
                modifiers, key = _code(wanted)
                if user32.RegisterHotKey(None, HOTKEY_ID, modifiers, key):
                    registered = wanted
                    _set_status(active=True, label=label(wanted), error='')
                else:
                    logging.warning('Stop hotkey %s is used by another program; the Stop button still works', label(wanted))
                    _set_status(active=False, label=label(wanted), error=f'{label(wanted)} 已被其他程序占用，请在设置里换一个')
                    next_read = 0.0
                    if quitting.wait(5):
                        break
                    continue
            # Hotkey messages go to this thread's queue; poll so the thread can end with the client.
            while user32.PeekMessageW(ctypes.byref(message), None, WM_HOTKEY, WM_HOTKEY, PM_REMOVE):
                if message.wParam == HOTKEY_ID:
                    try:
                        on_press()
                    except Exception:
                        logging.exception('Stop hotkey handler failed')
            time.sleep(0.1)
    finally:
        if registered is not None:
            user32.UnregisterHotKey(None, HOTKEY_ID)
        _set_status(active=False)
    return registered is not None or quitting.is_set()
