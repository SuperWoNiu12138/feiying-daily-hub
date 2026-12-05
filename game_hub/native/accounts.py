"""Several game accounts per game (StarRail, ZZZ), switched by the games' own saved login (user request 2026-10-29).

The miHoYo SDK keeps the current login in HKCU\\Software\\miHoYo\\<game>\\MIHOYOSDK_ADL_PROD_*. Saving an account
copies those values while the user is logged in; running it writes them back before a cold game start, so nothing
is typed. No account name or password is ever stored (user, 2026-10-29): a login page means the saved login has
expired and the user saves the account again. Saved logins are encrypted with Windows DPAPI for the current Windows
user, live only in the platform database (never in diagnostics, logs or evidence), and an account is only ever used
after the game shows the UID it was saved with."""
import base64
import ctypes
import json
import re
import secrets
import time
from ctypes import wintypes
from pathlib import Path

from pydantic import ValidationError

from .config import NativeConfig, task_items
from .session import Attention

GAMES = ('starrail', 'zzz')
# What one account may set for itself, each group inherited from the game's config until the account has its own.
# The game path, window, capture method and timeout stay shared.
SETTING_GROUPS = {
    'tasks': ('tasks',),
    'power': ('stage', 'rounds', 'auto_battle_confirmed', 'zzz_hold_attack_confirmed', 'zzz_battle_mode',
              'zzz_preset_team', 'zzz_craft_batteries', 'zzz_craft_count', 'zzz_battery_sweep', 'zzz_sweep_count',
              'sr_quick_farm'),
    'equipment': ('filter_equipment', 'rules', 'allow_partial_discard', 'discard_unconfigured_sets',
                  'skip_unreadable_equipment', 'equipment_reread_seconds'),
    'coffee': ('coffee', 'allow_coffee_purchase'),
}
REGISTRY = {'starrail': r'Software\miHoYo\崩坏：星穹铁道', 'zzz': r'Software\miHoYo\绝区零'}
LOGIN_PREFIX = 'MIHOYOSDK_ADL_PROD'
ENTROPY = b'FeiyingDailyHub-accounts-v1'
MAX_ACCOUNTS = 20
# Where each game prints the UID on a 1920x1080 frame; a tight only_rec read finds it on every
# historical ZZZ frame and on StarRail world/menu frames (offline probe 2026-10-29).
UID_REGIONS = {'starrail': (20, 1030, 330, 1075), 'zzz': (1700, 1045, 1920, 1080)}
UID_PATTERN = re.compile(r'UID[:：]?(\d{6,12})')
CLOSE_WAIT_SECONDS = 30
KILL_WAIT_SECONDS = 15


class NeedsLogin(Attention):
    """The saved login no longer works and the account cannot be logged in without the user."""


def login_expired(name):
    """UI.ready() hook for a saved account: its login page means the saved login no longer works."""
    def handler():
        raise NeedsLogin(f'「{name}」保存的登录已失效：请在游戏里重新登录这个号，再点「保存当前账号」')
    return handler


class AccountMismatch(Attention):
    """The game shows another UID than the account was saved with: the switch itself did not work."""


class _Blob(ctypes.Structure):
    _fields_ = [('cbData', wintypes.DWORD), ('pbData', ctypes.POINTER(ctypes.c_char))]


def _blob(data):
    buffer = ctypes.create_string_buffer(data, len(data))
    return _Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))), buffer


def _dpapi(function, data):
    crypt = ctypes.WinDLL('crypt32', use_last_error=True)
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    source, keep = _blob(data)
    entropy, keep_entropy = _blob(ENTROPY)
    result = _Blob()
    # CRYPTPROTECT_UI_FORBIDDEN: never show a prompt from the worker.
    if not getattr(crypt, function)(ctypes.byref(source), None, ctypes.byref(entropy), None, None, 0x1,
                                     ctypes.byref(result)):
        raise Attention('Windows 无法' + ('加密' if function == 'CryptProtectData' else '解密') +
                        '保存的账号数据（只能由保存它的 Windows 用户读取）')
    try:
        return ctypes.string_at(result.pbData, result.cbData)
    finally:
        kernel.LocalFree(result.pbData)


def protect(text):
    return base64.b64encode(_dpapi('CryptProtectData', text.encode('utf-8'))).decode('ascii')


def unprotect(value):
    return _dpapi('CryptUnprotectData', base64.b64decode(value)).decode('utf-8')


def read_login(game):
    """The game's saved login values as {name: [type, base64]}; {} when nobody is logged in."""
    import winreg
    values = {}
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, REGISTRY[game]) as key:
            index = 0
            while True:
                try:
                    name, data, kind = winreg.EnumValue(key, index)
                except OSError:
                    break
                index += 1
                if name.startswith(LOGIN_PREFIX) and isinstance(data, bytes):
                    values[name] = [kind, base64.b64encode(data).decode('ascii')]
    except FileNotFoundError:
        pass
    return values


def write_login(game, values):
    """Replace the game's saved login with values (from read_login); {} logs it out locally."""
    import winreg
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, REGISTRY[game], 0,
                            winreg.KEY_READ | winreg.KEY_SET_VALUE) as key:
        for name in read_login(game):
            if name not in values:
                winreg.DeleteValue(key, name)
        for name, (kind, data) in values.items():
            if not name.startswith(LOGIN_PREFIX):
                raise ValueError('登录快照含有不属于登录记录的项目')
            winreg.SetValueEx(key, name, 0, kind, base64.b64decode(data))


def game_processes(game_path):
    import psutil
    target = Path(game_path).resolve()
    found = []
    for process in psutil.process_iter(['exe']):
        try:
            if process.info['exe'] and Path(process.info['exe']).resolve() == target:
                found.append(process)
        except (OSError, psutil.Error):
            continue
    return found


def close_game(game_path, log=None, sleep=time.sleep):
    """Close the saved game EXE (window close first, then end the process). True if one was running."""
    import psutil
    from .session import game_windows
    processes = game_processes(game_path)
    if not processes:
        return False
    if log:
        log('关闭游戏，准备切换账号')
    user32 = ctypes.WinDLL('user32', use_last_error=True)
    for window, _ in game_windows(game_path)[0]:
        user32.PostMessageW(wintypes.HWND(window.hwnd), 0x0010, 0, 0)  # WM_CLOSE
    _, alive = psutil.wait_procs(processes, timeout=CLOSE_WAIT_SECONDS)
    for process in alive:
        try:
            process.terminate()
        except psutil.Error:
            pass
    _, alive = psutil.wait_procs(alive, timeout=KILL_WAIT_SECONDS)
    if alive:
        raise Attention('游戏没有退出，未切换账号；请手动关闭游戏后再执行')
    sleep(2)  # let the SDK finish writing its files before the login values change
    return True


def read_uid(session, game, attempts=6):
    """The UID the game shows, confirmed by two equal reads at >= .95; None if it never shows."""
    region = UID_REGIONS[game]
    seen = []
    for _ in range(attempts):
        session.read()
        for word in session.ocr_region(region, threshold=.5):
            match = UID_PATTERN.search(re.sub(r'\s+', '', word.text))
            if match and word.score >= .95:
                seen.append(match.group(1))
                break
        if len(seen) >= 2 and seen[-1] == seen[-2]:
            return seen[-1]
        session.sleep(1)
    return None


def tail(uid):
    return str(uid)[-4:] if uid else ''


def merged_values(base, settings):
    """The config values one account runs with: its own groups over the game's saved config."""
    values = base.model_dump()
    for group, fields in SETTING_GROUPS.items():
        own = (settings or {}).get(group)
        if own is not None:
            values.update({field: own[field] for field in fields if field in own})
    return values


def invalid_reason(exc):
    return str(exc.errors()[0]['msg']).removeprefix('Value error, ')


class Accounts:
    """Saved accounts of one game, in run order; the database row is never sent to the UI as is."""

    def __init__(self, store, game):
        if game not in GAMES:
            raise ValueError('多账号只支持崩坏：星穹铁道和绝区零')
        self.store, self.game = store, game

    def _key(self):
        return 'accounts_' + self.game

    def all(self):
        accounts = list(self.store.setting(self._key()) or [])
        if any('password' in a or 'username' in a for a in accounts):
            self._save(accounts)  # v1.0.33-34 could store passwords; they are no longer kept
        return accounts

    def _save(self, accounts):
        for account in accounts:
            account.pop('username', None)
            account.pop('password', None)
        self.store.set_setting(self._key(), accounts)

    def get(self, account_id):
        return next((a for a in self.all() if a['id'] == account_id), None)

    def enabled(self):
        return [a for a in self.all() if a.get('enabled', True)]

    @staticmethod
    def public(account):
        return {'id': account['id'], 'name': account['name'], 'uid_tail': tail(account.get('uid')),
                'enabled': account.get('enabled', True),
                'status': account.get('status', 'ok'), 'created_at': account.get('created_at'),
                'last_success': account.get('last_success'), 'settings': account.get('settings') or {}}

    def listing(self):
        return [self.public(a) for a in self.all()]

    def expired(self):
        """Enabled accounts whose saved login stopped working, in saved order: name only, nothing decrypted."""
        return [{'id': a['id'], 'name': a['name']} for a in self.enabled() if a.get('status') == 'needs_login']

    def add_current(self, uid, login, name):
        """Save the logged-in account; the same UID updates its saved login instead of adding a copy."""
        if not login:
            raise ValueError('没有找到游戏保存的登录记录，请先在游戏里登录到这个号')
        name = (name or '').strip() or ('账号 ' + tail(uid))
        if len(name) > 30:
            raise ValueError('备注名最多 30 个字')
        accounts = self.all()
        existing = next((a for a in accounts if a.get('uid') == uid), None)
        if existing is None:
            if len(accounts) >= MAX_ACCOUNTS:
                raise ValueError(f'最多保存 {MAX_ACCOUNTS} 个账号')
            existing = {'id': secrets.token_hex(4), 'uid': uid, 'enabled': True,
                        'created_at': time.strftime('%Y-%m-%dT%H:%M:%S')}
            accounts.append(existing)
        existing.update(name=name, login=protect(json.dumps(login)), status='ok')
        self._save(accounts)
        return self.public(existing)

    def update(self, changes):
        """Reorder, rename, enable/disable; ids must match the saved list."""
        accounts = {a['id']: a for a in self.all()}
        if sorted(c['id'] for c in changes) != sorted(accounts):
            raise ValueError('账号列表已变化，请刷新后再保存')
        ordered = []
        for change in changes:
            account = accounts[change['id']]
            name = (change.get('name') or '').strip()
            if not name or len(name) > 30:
                raise ValueError('备注名需要 1–30 个字')
            account.update(name=name, enabled=bool(change.get('enabled', True)))
            ordered.append(account)
        self._save(ordered)
        return self.listing()

    def save_settings(self, account_id, settings, base):
        """Replace the account's own groups; a group left out follows the game's config again."""
        accounts = self.all()
        account = next((a for a in accounts if a['id'] == account_id), None)
        if account is None:
            raise ValueError('没有这个账号')
        for group, values in settings.items():
            if group not in SETTING_GROUPS or set(values) - set(SETTING_GROUPS[group]):
                raise ValueError('账号设置含有不支持的项目')
        try:
            config = NativeConfig.model_validate(merged_values(base, settings)).model_dump()
        except ValidationError as exc:
            raise ValueError(invalid_reason(exc)) from exc
        account['settings'] = {group: {field: config[field] for field in SETTING_GROUPS[group]} for group in settings}
        self._save(accounts)
        return self.listing()

    def plan(self, base, task_ids=None):
        """Each enabled account with work in this run, in saved order: {id: {tasks, config, error}}.

        task_ids narrows a single-item run. A config that no longer validates (the game's config changed under an
        account's own groups) keeps its items and reason, so only that account is reported and the run moves on."""
        plans = {}
        for account in self.enabled():
            values = merged_values(base, account.get('settings'))
            wanted = values['tasks'] if task_ids is None else [t for t in values['tasks'] if t in task_ids]
            tasks = [item['id'] for item in task_items(self.game, wanted)]
            if not tasks:
                continue
            try:
                config, error = NativeConfig.model_validate(values).model_dump(), None
            except ValidationError as exc:
                config, error = None, invalid_reason(exc)
            plans[account['id']] = {'name': account['name'], 'tasks': tasks, 'config': config, 'error': error}
        return plans

    def delete(self, account_id):
        accounts = [a for a in self.all() if a['id'] != account_id]
        if len(accounts) == len(self.all()):
            raise ValueError('没有这个账号')
        self._save(accounts)
        return self.listing()

    def login_values(self, account):
        return json.loads(unprotect(account['login']))

    def record(self, account_id, *, login=None, status=None, success=False):
        """After a run: keep the refreshed login, the login state and the last success time."""
        accounts = self.all()
        account = next((a for a in accounts if a['id'] == account_id), None)
        if account is None:
            return
        if login:
            account['login'] = protect(json.dumps(login))
        if status:
            account['status'] = status
        if success:
            account['last_success'] = time.strftime('%Y-%m-%dT%H:%M:%S')
        self._save(accounts)
