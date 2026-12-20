"""MaaEnd's own update when the platform opens it.

MaaEnd (the MXU interface) checks for an update every time it opens and, when one downloads, installs it
and restarts by itself (MXU App.tsx / InstallConfirmModal.tsx). The user asked on 2026-10-28 that a run
wait for that instead of stopping, then dismiss the update and announcement notices and press Start on the
new version. This module only reads MaaEnd's logs in <root>/debug; it never clicks or edits anything."""
import copy
import re
import time
from pathlib import Path

from .native.session import Cancelled

CHECK_WAIT = 30      # MaaEnd logs its update check within seconds of opening
DOWNLOAD_WAIT = 30   # an update without a download link (no Mirror酱 CDK, GitHub unreachable) never starts
UPDATE_LIMIT = 20 * 60

NO_UPDATE = re.compile(r'更新检查完成[^\n]*有更新=false|自动检查更新失败|跳过自动更新检查')
HAS_UPDATE = re.compile(r'更新检查完成[^\n]*有更新=true|检测到待安装更新')
DOWNLOADING = re.compile(r'commands::download\] download_file:|检测到待安装更新')
DOWNLOAD_FAILED = re.compile(r'更新下载失败|更新下载出错')
# The second form since 2026-12-17's MaaEnd (MXU update.rs: "{kind}成功"); four runs waited 20 minutes for the first.
INSTALLED = re.compile(r'apply_(full|incremental)_update success|fallback_update success|(全量|增量)更新成功')


class LogTail:
    """Whole lines MaaEnd appends to its debug logs after this object is made."""

    def __init__(self, root):
        self.folder = Path(root) / 'debug'
        self.offsets = {path: path.stat().st_size for path in self.files()}

    def files(self):
        try:
            return [path for path in self.folder.glob('*.log') if path.is_file()]
        except OSError:
            return []

    def read(self):
        text = []
        for path in self.files():
            start = self.offsets.get(path, 0)
            try:
                size = path.stat().st_size
                start = 0 if size < start else start
                if size <= start:
                    continue
                with path.open('rb') as handle:
                    handle.seek(start)
                    data = handle.read(size - start)
            except OSError:
                continue
            end = data.rfind(b'\n') + 1
            self.offsets[path] = start + end
            text.append(data[:end].decode('utf-8', 'replace'))
        return ''.join(text)


def trim_new_globals(before, trimmed, declared, added, retired):
    """The same for the global options (2026-12-14/15: a new version added KeymapMove there)."""
    known, values = before.get('globalOptionValues') or {}, trimmed.get('globalOptionValues')
    if not isinstance(known, dict) or not isinstance(values or {}, dict):
        return
    gone = [key for key in known if declared and key not in declared and key not in (values or {})]
    if gone and values is None:
        values = trimmed['globalOptionValues'] = {}
    for key in gone:
        retired.append(('全局选项', key))
        values[key] = copy.deepcopy(known[key])
    for key in [key for key in values or {} if key not in known]:
        added.append(('全局选项', key))
        del values[key]
    if not values and 'globalOptionValues' in trimmed and before.get('globalOptionValues') is None:
        trimmed['globalOptionValues'] = None


def without_new_options(before, after, instance_id, declared=None):
    """`after` as the user's choices would read without what MaaEnd changed by itself on loading its new version,
    with the (task, option) pairs it added and those it retired.

    MXU (appStore importConfig) gives every saved task the options its new version introduced, at their
    defaults, and saves the config (2026-10-29: StashBackpackArea); it also drops saved values of options the new
    version no longer declares. `declared` is the set of option names the new version declares (None when it
    could not be read: nothing counts as retired). A choice that changed, or disappeared while its option is still
    declared, still fails the options fingerprint."""
    trimmed = copy.deepcopy(after)
    added, retired = [], []
    trim_new_globals(before, trimmed, declared, added, retired)
    old = next((item for item in before.get('instances', []) if item.get('id') == instance_id), None)
    new = next((item for item in trimmed.get('instances', []) if item.get('id') == instance_id), None)
    if old is None or new is None:
        return trimmed, added, retired
    previous = {task.get('id'): task for task in old.get('tasks', [])}
    for task in new.get('tasks', []):
        saved = previous.get(task.get('id'))
        values = task.get('optionValues')
        if saved is None:
            continue
        known = saved.get('optionValues') or {}
        if declared and isinstance(known, dict):
            # MXU drops a saved value whose option the new version no longer declares ('选项 "X" 已不存在，已丢弃
            # 保存值', 2026-11-19: TrialOfSwordmancyRecoverBeforeBattle). That choice cannot be made any more, so
            # it is put back for the comparison; an option the new version still declares must keep its value.
            gone = [key for key in known if key not in declared and key not in (values or {})]
            if gone and values is None:
                values = task['optionValues'] = {}
            if gone and isinstance(values, dict):
                for key in gone:
                    retired.append((task.get('taskName', ''), key))
                    values[key] = copy.deepcopy(known[key])
        if not isinstance(values, dict):
            continue
        for key in [key for key in values if key not in known]:
            added.append((task.get('taskName', ''), key))
            del values[key]
        if 'optionValues' not in saved and not values:
            del task['optionValues']
    return trimmed, added, retired


def changed_settings(before, after):
    """Where two Catalog.choices differ, as setting names without their values, so a stop can say what changed.

    The 2026-10-29 diagnostic package of a friend's run only said "任务设置有变化" and held no MaaEnd config,
    so nobody could tell which setting it was."""
    def walk(old, new, path):
        if old == new:
            return []
        if isinstance(old, dict) and isinstance(new, dict):
            found = []
            for key in list(old) + [key for key in new if key not in old]:
                name = f'{path}.{key}' if path else str(key)
                if key not in old:
                    found.append(name + '（新增）')
                elif key not in new:
                    found.append(name + '（已删除）')
                else:
                    found += walk(old[key], new[key], name)
            return found
        if isinstance(old, list) and isinstance(new, list) and len(old) == len(new):
            return [name for index, (a, b) in enumerate(zip(old, new)) for name in walk(a, b, f'{path}[{index}]')]
        return [path or '（整体）']

    found = []
    old_instance, new_instance = dict(before['instance']), dict(after['instance'])
    old_tasks, new_tasks = old_instance.pop('tasks', None), new_instance.pop('tasks', None)
    if isinstance(old_tasks, list) and isinstance(new_tasks, list):
        label = lambda task: str(task.get('taskName') or task.get('id'))
        old_by_id = {task.get('id'): task for task in old_tasks}
        new_by_id = {task.get('id'): task for task in new_tasks}
        for task in old_tasks:
            if task.get('id') not in new_by_id:
                found.append(label(task) + '（任务已移除）')
        for task in new_tasks:
            saved = old_by_id.get(task.get('id'))
            if saved is None:
                found.append(label(task) + '（新任务）')
                continue
            options = walk(saved.get('optionValues'), task.get('optionValues'), label(task))
            rest = walk({k: v for k, v in saved.items() if k != 'optionValues'},
                        {k: v for k, v in task.items() if k != 'optionValues'}, label(task))
            found += options + rest
        shared = [task.get('id') for task in new_tasks if task.get('id') in old_by_id]
        if shared != [task.get('id') for task in old_tasks if task.get('id') in new_by_id]:
            found.append('任务顺序')
    else:
        new_instance['tasks'], old_instance['tasks'] = new_tasks, old_tasks
    found += walk(old_instance, new_instance, '')
    found += walk(before['global'], after['global'], '全局选项')
    found += walk(before['settings'], after['settings'], 'settings')
    return found


def wait_for_update(tail, find, stopping, log, upgraded=lambda: False, *, clock=None, sleep=None):
    """Return True once a MaaEnd that updated itself serves again, False when there was no update to wait for.

    `find` returns the endpoint serving the selected instance with the files now on disk, or None; during the
    restart the old process still serves the old version, so it does not count. `upgraded` tells whether the version
    on disk is no longer the one MaaEnd was opened with, which counts as installed whatever MaaEnd logs."""
    clock, sleep = clock or time.monotonic, sleep or time.sleep
    started = clock()
    seen = ''
    state = 'checking'
    since = started
    while True:
        if stopping():
            raise Cancelled()
        seen += tail.read()
        if state == 'checking':
            if HAS_UPDATE.search(seen) or DOWNLOADING.search(seen):
                state, since = 'update', clock()
                log('MaaEnd 发现新版本，正在自动更新；等它更新并重启后再开始任务')
            elif NO_UPDATE.search(seen) or clock() - started > CHECK_WAIT:
                return False
        if state == 'update':
            if INSTALLED.search(seen) or upgraded():
                state = 'restart'
                log('MaaEnd 更新已安装，等待它重启')
            elif DOWNLOAD_FAILED.search(seen):
                log('MaaEnd 更新下载失败，继续使用当前版本', 'warning')
                return False
            elif not DOWNLOADING.search(seen) and clock() - since > DOWNLOAD_WAIT:
                return False
        if state == 'restart' and find():
            log('MaaEnd 已更新并重启')
            return True
        if clock() - started > UPDATE_LIMIT:
            raise ValueError('MaaEnd 自动更新 20 分钟仍未完成，未点击开始；请查看 MaaEnd')
        sleep(1)
