"""Use MaaEnd's own current tab and Start button; never rebuild its task plan."""
import json
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import httpx
import psutil

from .adapters import classify_result, desktop_ready, tool_processes, update_items
from .catalog import Catalog
from .paths import SOURCE_ROOT
from .redact import redact
from .endfield_launcher import ensure_game, launch_spec
from .maa_update import LogTail, changed_settings, wait_for_update, without_new_options
from .native.session import Attention, Cancelled, game_windows, is_hung_window
from .external_process import popen as external_popen


class MxuClient:
    def __init__(self, catalog, client=None):
        self.catalog = catalog
        self.client = client or httpx.Client(timeout=httpx.Timeout(2, connect=.2), trust_env=False)
        self.owned = client is None

    def __enter__(self): return self
    def __exit__(self, *args):
        if self.owned: self.client.close()

    def get(self, endpoint, route):
        r = self.client.get(endpoint+'/api/'+route)
        r.raise_for_status()
        return r.json()

    def find(self):
        config, _ = self.catalog.load()
        instance_id = config.get('lastActiveInstanceId')
        expected = self.catalog.fingerprint(instance_id) if instance_id else None
        matches = []
        port = int(config.get('settings', {}).get('webServerPort') or 12701)
        if not 1 <= port <= 65535:
            raise ValueError('MaaEnd 服务端口无效')
        for candidate in range(port, min(port+10, 65536)):
            endpoint = f'http://127.0.0.1:{candidate}'
            try:
                identity = self.get(endpoint, 'interface')
                if identity.get('interface', {}).get('name') == 'MaaEnd' and Path(identity.get('basePath', '')).resolve() == self.catalog.root:
                    # An old/splash MaaEnd may retain another local web server
                    # for the same install. Never pick the first port blindly.
                    if self.busy(endpoint):
                        return endpoint  # caller refuses a pre-existing run
                    live = self.get(endpoint, 'config')
                    if (live.get('lastActiveInstanceId') == instance_id and
                            self.catalog.fingerprint(instance_id, live, identity['interface']) == expected):
                        matches.append(endpoint)
            except (httpx.HTTPError, ValueError, TypeError):
                pass
        if len(matches) > 1:
            raise ValueError('检测到多份相同配置的 MaaEnd 服务，请只保留一个 MaaEnd 窗口后重试；未开始任务')
        return matches[0] if matches else None

    def states(self, endpoint):
        states = self.get(endpoint, 'maa/state').get('instances')
        if not isinstance(states, dict): raise ValueError('无法可靠读取 MaaEnd 状态')
        return states

    def busy(self, endpoint):
        return [key for key, state in self.states(endpoint).items()
                if state.get('is_running') or state.get('task_run_state', {}).get('overall_status') == 'Running']

    def validate_config(self, endpoint, instance_id, fingerprint):
        identity = self.get(endpoint, 'interface')
        if identity.get('interface', {}).get('name') != 'MaaEnd' or Path(identity.get('basePath','')).resolve() != self.catalog.root:
            raise ValueError('MaaEnd 服务身份变化，未开始任务')
        config = self.get(endpoint, 'config')
        if (config.get('lastActiveInstanceId') != instance_id
                or self.catalog.fingerprint(instance_id, config, identity['interface']) != fingerprint):
            raise ValueError('MaaEnd 当前实例或任务选项已变化，请核对后重新开始')


def control_button(directory, run_id, action, mxu, endpoint):
    args = ['--maa-control-button', str(directory), run_id, action]
    elevated = mxu.get(endpoint, 'system/is-elevated').get('elevated') is True
    if elevated:
        import ctypes
        if not ctypes.windll.shell32.IsUserAnAdmin():
            from .tool_windows import run_elevated_helper
            return run_elevated_helper(args, module='game_hub.maa_current')
    command = [sys.executable, *args] if getattr(sys, 'frozen', False) else [sys.executable, '-m', 'game_hub.maa_current', *args]
    result = subprocess.run(command, cwd=SOURCE_ROOT, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0), timeout=50)
    if result.returncode:
        raise ValueError('MaaEnd 按钮操作未完成，可能已取消、实例变化或按钮不可用；请查看 MaaEnd')
    return True


# What MaaEnd logs when someone presses Stop in its own window (2026-10-27, confirmed by the user).
MAA_STOP_LINE = '任务开始: 停止任务'
# 2026-11-02: the game froze on a loading screen for 18 and 49 minutes while MaaEnd kept waiting and the queue with it.
HUNG = 'hung'  # what monitor returns to execute, never a run's result
HUNG_LIMIT = 180  # seconds of unbroken "not responding" before MaaEnd is stopped
HUNG_CHECK_SECONDS = 5
HUNG_STOP_WAIT = 30
HUNG_ATTEMPTS = 3  # starts of one run, the first included (user request 2026-11-02)
HUNG_RESTART_WAIT = 60  # ACE's popup after a hang asks for 30 seconds before its driver loads again


def game_window_hung(catalog, instance_id):
    """Includes hidden windows: Windows hides a hung window behind its ghost copy."""
    _, game, title = launch_spec(catalog, instance_id)
    return any(is_hung_window(window.hwnd) for window, _ in game_windows(game, title, True)[0])


class CurrentMaaAdapter:
    def __init__(self, store, client_factory=MxuClient, controller=control_button, hang_check=None):
        self.store, self.client_factory, self.controller = store, client_factory, controller
        self.hang_check = hang_check

    def execute(self, run, stopping):
        """A hang closes the game and starts the whole run again, MaaEnd's own plan included."""
        for attempt in range(1, HUNG_ATTEMPTS + 1):
            status, message = self.attempt(run, stopping)
            if status != HUNG:
                return status, message
            try:
                from .native import accounts
                accounts.close_game(launch_spec(Catalog(self.store), run['snapshot']['instance_id'])[1])
            except (Attention, ValueError, OSError, StopIteration, psutil.Error):
                return 'needs_attention', message + '，没能关闭游戏，请手动关闭'
            if attempt == HUNG_ATTEMPTS:
                break
            self.store.event(run['id'], f'已关闭游戏，{HUNG_RESTART_WAIT} 秒后重新开始（{attempt + 1}/{HUNG_ATTEMPTS}）', 'warning')
            deadline = time.monotonic() + HUNG_RESTART_WAIT
            while time.monotonic() < deadline:
                if stopping():
                    return 'cancelled', '已取消，未重新开始；MaaEnd 已停止，游戏已关闭'
                time.sleep(.4)
            run = self.store.run(run['id'], internal=True)  # an update during the last attempt changed its snapshot
            run['items'] = [{**item, 'status': 'pending'} for item in run['items']]
            self.store.update(run['id'], items=run['items'])
        return 'needs_attention', f'终末地窗口连续 {HUNG_ATTEMPTS} 次无响应，MaaEnd 已停止，游戏已关闭'

    def attempt(self, run, stopping):
        catalog = Catalog(self.store)
        snapshot = run['snapshot']
        instance_id = snapshot['instance_id']
        if catalog.current()['id'] != instance_id or catalog.fingerprint(instance_id) != snapshot['fingerprint']:
            return 'needs_attention', '排队期间 MaaEnd 当前实例或任务设置变化，未开始任务'
        ready, reason = desktop_ready()
        if not ready: return 'needs_attention', reason
        if stopping(): return 'cancelled', '任务在开始前已取消'
        with self.client_factory(catalog) as mxu:
            endpoint = mxu.find()
            if endpoint:
                mxu.validate_config(endpoint, instance_id, snapshot['fingerprint'])
                if mxu.busy(endpoint):
                    return 'needs_attention', 'MaaEnd 已在执行，未接管，也未操作启动器'
            elif tool_processes(catalog.root):
                return 'needs_attention', 'MaaEnd 已运行但服务不可访问，请启用本机 Web 服务；未操作启动器'
            try:
                ensure_game(catalog, snapshot, stopping,
                            lambda message: self.store.event(run['id'], message),
                            self.store.directory / 'native-runs' / run['id'])
            except Cancelled:
                return 'cancelled', '已取消游戏启动；未点击 MaaEnd 开始，未关闭用户游戏或启动器'
            except (ValueError, OSError) as exc:
                return 'needs_attention', redact(str(exc))
            if snapshot.get('launch_only'):
                items = run['items']
                for item in items:
                    item['status'] = 'succeeded'
                self.store.update(run['id'], items=items)
                return 'succeeded', '已通过官方启动器确认终末地游戏窗口就绪；未打开或开始 MaaEnd 日常'
            if not endpoint:
                if tool_processes(catalog.root):
                    return 'needs_attention', 'MaaEnd 已运行但服务不可访问，请在 MaaEnd 中启用本机 Web 服务；未重复启动'
                # Start without --autostart. The GUI owns connection, preactions,
                # task options and postactions when its Start button is invoked.
                self.store.event(run['id'], '正在打开 MaaEnd，等待界面与本机服务就绪；不会重复启动')
                tail = LogTail(catalog.root)
                before, opened = catalog.load()
                def upgraded():
                    try:
                        return catalog.load()[1].get('version') != opened.get('version')
                    except (ValueError, OSError):  # the installer is replacing the files
                        return False
                catalog.open_gui()
                deadline = time.monotonic()+120
                while not endpoint and time.monotonic()<deadline:
                    if stopping(): return 'cancelled', '已取消，未点击 MaaEnd 开始'
                    time.sleep(.3)
                    endpoint = mxu.find()
                if not endpoint: return 'needs_attention', 'MaaEnd 启动后未能连接本机服务，未点击开始'
                try:
                    updated = wait_for_update(tail, mxu.find, stopping,
                                              lambda message, level='info': self.store.event(run['id'], message, level),
                                              upgraded)
                except Cancelled:
                    return 'cancelled', '已取消，未点击 MaaEnd 开始'
                except ValueError as exc:
                    return 'needs_attention', str(exc)
                if updated:
                    # The restarted MaaEnd reconnects the game and saves its config for a few seconds; one
                    # look can miss it (2026-10-29), so keep looking as when it first opened.
                    deadline = time.monotonic()+60
                    endpoint = mxu.find()
                    while not endpoint and time.monotonic()<deadline:
                        if stopping(): return 'cancelled', '已取消，未点击 MaaEnd 开始'
                        time.sleep(.3)
                        endpoint = mxu.find()
                    if not endpoint: return 'needs_attention', 'MaaEnd 更新重启后未能连接本机服务，未点击开始'
                    after, interface = catalog.load()
                    trimmed, added, retired = without_new_options(before, after, instance_id,
                                                                  catalog.options(interface))
                    if catalog.fingerprint(instance_id, trimmed, interface, options_only=True) != snapshot.get('options_fingerprint'):
                        changed = changed_settings(catalog.choices(instance_id, before), catalog.choices(instance_id, trimmed))
                        where = ('：' + '、'.join(changed[:8]) + (f' 等 {len(changed)} 处' if len(changed) > 8 else '')
                                 if changed else '（与提交时不同，但 MaaEnd 打开前后的配置相同，可能是排队期间改过）')
                        return 'needs_attention', redact('MaaEnd 更新后当前实例的任务设置有变化' + where
                                                         + '；请在 MaaEnd 中核对后重新开始；未点击开始')
                    if added:
                        self.store.event(run['id'], 'MaaEnd 新版本新增选项并使用它自己的默认值：'
                                         + '、'.join(f'{task}.{key}' for task, key in added) + '；你原有的选择未变，继续')
                    if retired:
                        self.store.event(run['id'], 'MaaEnd 新版本已删除选项并丢弃其保存值：'
                                         + '、'.join(f'{task}.{key}' for task, key in retired) + '；继续', 'warning')
                    # Same choices on the new version: carry the run over to it. The permission helper
                    # reads this snapshot back, so it is saved before the Start button is touched.
                    snapshot = {**snapshot, 'fingerprint': catalog.fingerprint(instance_id, after, interface)}
                    run = {**run, 'snapshot': snapshot}
                    self.store.update(run['id'], snapshot=snapshot)
            mxu.validate_config(endpoint, instance_id, snapshot['fingerprint'])
            if mxu.busy(endpoint): return 'needs_attention', 'MaaEnd 已在执行，未重复开始，也未接管手动任务'
            baseline = mxu.states(endpoint).get(instance_id, {}).get('task_run_state', {})
            seen = set()
            self.logs(mxu, endpoint, run, seen, seed=True)
            if stopping(): return 'cancelled', '已取消，未点击 MaaEnd 开始'
            self.store.event(run['id'], '使用 MaaEnd 当前实例：'+snapshot['instance_name']+'；正在触发其开始按钮，若有 Windows 权限提示请确认')
            try:
                self.controller(self.store.directory, run['id'], 'start', mxu, endpoint)
            except (ValueError, subprocess.TimeoutExpired) as exc:
                return 'unknown', '开始按钮操作未能确认，请核对 MaaEnd；不会自动重试：'+redact(str(exc))
            return self.monitor(mxu, endpoint, run, baseline, stopping, seen)

    def logs(self, mxu, endpoint, run, seen, seed=False):
        """Record MaaEnd's new log lines as run events and return their texts."""
        fresh = []
        try:
            for entry in mxu.get(endpoint, 'logs').get(run['snapshot']['instance_id'], []):
                key = entry.get('id') or (entry.get('timestamp'), entry.get('message'))
                if key not in seen:
                    seen.add(key)
                    if not seed:
                        message = str(entry.get('message',''))
                        fresh.append(message.strip())
                        self.store.event(run['id'], redact(message), str(entry.get('type','info')))
        except (httpx.HTTPError, ValueError, TypeError, AttributeError):
            pass
        return fresh

    def stopped_in_maa(self, run, items, reported_failed):
        """The user pressed Stop in MaaEnd's own window: MaaEnd then marks every unfinished task failed.

        Only a task MaaEnd logged as failed before the stop stays failed; the rest were stopped, not broken
        (2026-10-27 run 1f3d81fa and a friend's 2026-10-29 run 06a6e68d both looked like 15 failures)."""
        items = [{**item, 'status': item['status'] if item['status'] == 'succeeded' or item['label'] in reported_failed
                  else 'cancelled'} for item in items]
        self.store.update(run['id'], items=items)
        done = sum(item['status'] == 'succeeded' for item in items)
        failed = [item['label'] for item in items if item['status'] == 'failed']
        if failed:
            return 'failed', (f'MaaEnd 报告「{"、".join(failed)}」失败，之后在 MaaEnd 中被手动停止；'
                              f'已完成 {done} 项，未完成的项目不计为成功')
        return 'cancelled', f'已在 MaaEnd 中手动停止（不是平台停止的）；已完成 {done} 项，未执行的项目记为已取消'

    def window_hung(self, instance_id):
        try:
            return bool(self.hang_check() if self.hang_check else game_window_hung(Catalog(self.store), instance_id))
        except (ValueError, OSError, StopIteration, psutil.Error):
            return False  # no readable game window is not a hung one

    def monitor(self, mxu, endpoint, run, baseline, stopping, seen=None):
        instance_id = run['snapshot']['instance_id']
        started = time.monotonic()
        hung_since, next_hang_check = None, started + HUNG_CHECK_SECONDS
        timeout = run['snapshot']['timeout_seconds']
        fresh = False
        last_seen = started
        items = run['items']
        seen = seen if seen is not None else set()
        reported_failed, stop_seen = set(), []
        def read_logs():
            for line in self.logs(mxu, endpoint, run, seen):
                if line == MAA_STOP_LINE:
                    stop_seen.append(line)
                elif line.startswith('任务失败:'):
                    reported_failed.add(line.removeprefix('任务失败:').strip())
        while True:
            elapsed = time.monotonic()-started
            if time.monotonic() >= next_hang_check:
                next_hang_check = time.monotonic() + HUNG_CHECK_SECONDS
                if self.window_hung(instance_id):
                    if hung_since is None:
                        hung_since = time.monotonic()
                        self.store.event(run['id'], '终末地窗口开始无响应')
                elif hung_since is not None:
                    self.store.event(run['id'], f'终末地窗口恢复响应（{time.monotonic()-hung_since:.0f} 秒）')
                    hung_since = None
            hung = hung_since is not None and time.monotonic()-hung_since >= HUNG_LIMIT
            if stopping() or hung or elapsed >= timeout:
                reason = 'cancelled' if stopping() else HUNG if hung else 'failed'
                hang_note = f'终末地窗口无响应超过 {HUNG_LIMIT // 60} 分钟'
                if reason == HUNG:
                    self.store.event(run['id'], hang_note + '，正在停止 MaaEnd', 'warning')
                try:
                    # Stop the GUI's orchestration too, including preactions.
                    self.controller(self.store.directory, run['id'], 'stop', mxu, endpoint)
                    deadline = time.monotonic() + (HUNG_STOP_WAIT if reason == HUNG else 0)
                    while True:
                        if not mxu.states(endpoint).get(instance_id, {}).get('is_running'):
                            return reason, {'cancelled': 'MaaEnd 已确认停止', 'failed': '执行超时，MaaEnd 已停止',
                                            HUNG: hang_note + '，MaaEnd 已停止'}[reason]
                        if time.monotonic() >= deadline:
                            break
                        time.sleep(.4)
                except (ValueError, httpx.HTTPError):
                    pass
                if reason == HUNG:
                    return 'unknown', hang_note + '；无法确认 MaaEnd 已停止，未关闭软件和游戏，请检查'
                return 'unknown', '无法确认 MaaEnd 已停止；没有强制关闭用户的软件，请检查'
            try:
                state = mxu.states(endpoint).get(instance_id)
                read_logs()
                if state:
                    last_seen = time.monotonic()
                    current = state.get('task_run_state', {})
                    # Running or new framework task IDs distinguish this click
                    # from an identical, stale success left by the last run.
                    fresh |= bool(state.get('is_running') or current.get('overall_status')=='Running'
                                  or current.get('mappings') and current.get('mappings') != baseline.get('mappings'))
                    if fresh:
                        items = update_items(items, state)
                        self.store.update(run['id'], items=items, message='正在跟踪 MaaEnd 当前实例')
                        result = classify_result(items, state)
                        # MaaEnd logs its stop before the state ends, and its logs are read after the state.
                        if result and result[0] != 'succeeded' and stop_seen and not stopping():
                            return self.stopped_in_maa(run, items, reported_failed)
                        if result: return result
                if not fresh and elapsed > 90:
                    return 'unknown', '已触发开始，但未取得本次执行依据，请查看 MaaEnd 的连接、前置任务或提示；不会自动重试'
                if time.monotonic()-last_seen > 30:
                    return 'unknown', '与 MaaEnd 的状态连接中断，无法确认结果；未关闭软件'
            except (httpx.HTTPError, ValueError, TypeError):
                if elapsed > 30 and time.monotonic()-last_seen > 30:
                    return 'unknown', 'MaaEnd 状态无法访问，未将软件退出或失联视为成功'
            time.sleep(.4)


def control_main():
    # Read-only access to an already claimed request; never construct a Store or
    # another worker in this short-lived UI permission helper.
    try:
        if len(sys.argv)!=5 or sys.argv[1]!='--maa-control-button' or sys.argv[4] not in ('start','stop'):
            raise ValueError('参数无效')
        directory, run_id, action = Path(sys.argv[2]).resolve(), sys.argv[3], sys.argv[4]
        if len(run_id)!=32 or any(c not in '0123456789abcdef' for c in run_id): raise ValueError('执行编号无效')
        def request():
            with sqlite3.connect('file:'+(directory/'hub.sqlite3').as_posix()+'?mode=ro', uri=True) as db:
                row = db.execute('SELECT status,snapshot FROM runs WHERE id=?', (run_id,)).fetchone()
            if not row or row[0] not in (('running',) if action=='start' else ('running','cancelling')):
                raise ValueError('请求已取消或结束')
            snapshot = json.loads(row[1])
            if snapshot.get('engine')!='maa_current': raise ValueError('不是 MaaEnd 当前实例请求')
            return snapshot
        snapshot = request()
        root = Path(snapshot['root']).resolve()
        catalog = Catalog(SimpleNamespace(setting=lambda key, default: str(root)))
        with MxuClient(catalog) as mxu:
            endpoint = mxu.find()
            if not endpoint: raise ValueError('MaaEnd 服务不可用')
            if action=='start':
                mxu.validate_config(endpoint, snapshot['instance_id'], snapshot['fingerprint'])
                if mxu.busy(endpoint): raise ValueError('MaaEnd 正在运行')
            from .tool_windows import show_existing, maa_window_handle
            if not show_existing(tool_processes(root)): raise ValueError('无法显示 MaaEnd 主窗口')
            handle = maa_window_handle(root)
            request()  # Recheck cancellation after UAC and before UI invocation.
            ready = json.loads((directory/'desktop.json').read_text(encoding='utf-8'))
            base = 'http://127.0.0.1:'+str(int(ready['port']))
            command = ['powershell.exe','-NoProfile','-ExecutionPolicy','Bypass','-File',
                       str(SOURCE_ROOT/'assets/native/maa-control.ps1'), '-WindowHandle', str(handle),
                       '-Action',action,'-Endpoint',endpoint,'-InstanceId',snapshot['instance_id'],
                       '-HubUrl',base,'-RunId',run_id]
            from .external_process import windows_powershell_env
            process = external_popen(command, creationflags=subprocess.CREATE_NO_WINDOW, env=windows_powershell_env(),
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                raise SystemExit(process.wait(timeout=45))  # up to 15 s of notices, then 10 s for Start
            except subprocess.TimeoutExpired:
                process.terminate()
                process.wait(timeout=3)
                raise
    except (ValueError, OSError, KeyError, httpx.HTTPError, sqlite3.Error, subprocess.TimeoutExpired):
        raise SystemExit(1)


if __name__=='__main__':
    control_main()
