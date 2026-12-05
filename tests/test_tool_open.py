import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from game_hub.app import create_app
from game_hub.maintenance import cleanup_releases
from game_hub.store import Conflict


def test_maa_open_has_no_task_flags_or_config_edits(hub, monkeypatch):
    path = hub.catalog.root / 'config/mxu-MaaEnd.json'
    original = path.read_bytes()
    calls = []
    monkeypatch.setattr('game_hub.adapters.tool_processes', lambda _: [])
    monkeypatch.setattr('game_hub.catalog.subprocess.Popen', lambda command, **kwargs: calls.append(command) or SimpleNamespace(pid=123))
    result = hub.open_tool('endfield')
    assert calls == [[str(hub.catalog.root / 'MaaEnd.exe')]]
    assert result['pid'] == 123
    assert hub.store.runs() == []
    assert path.read_bytes() == original


def test_maa_autorun_setting_prevents_launch(hub, monkeypatch):
    path = hub.catalog.root / 'config/mxu-MaaEnd.json'
    config = json.loads(path.read_text())
    config['settings']['autoRunOnLaunch'] = True
    path.write_text(json.dumps(config))
    original = path.read_bytes()
    monkeypatch.setattr('game_hub.adapters.tool_processes', lambda _: [])
    monkeypatch.setattr('game_hub.catalog.subprocess.Popen', lambda *a, **k: pytest.fail('must not start'))
    with pytest.raises(ValueError, match='自动运行'):
        hub.open_tool('endfield')
    assert path.read_bytes() == original


def test_existing_window_is_reused(hub, monkeypatch):
    monkeypatch.setattr('game_hub.adapters.tool_processes', lambda _: [SimpleNamespace(pid=123)])
    monkeypatch.setattr('game_hub.tool_windows.show_existing', lambda processes: True)
    monkeypatch.setattr('game_hub.catalog.subprocess.Popen', lambda *a, **k: pytest.fail('must not duplicate'))
    assert hub.open_tool('endfield')['reused'] is True


def test_existing_window_failure_is_error_without_relaunch(hub, monkeypatch):
    monkeypatch.setattr('game_hub.adapters.tool_processes', lambda _: [SimpleNamespace(pid=123)])
    monkeypatch.setattr('game_hub.tool_windows.show_existing', lambda _: False)
    monkeypatch.setattr('game_hub.catalog.subprocess.Popen', lambda *a, **k: pytest.fail('must not duplicate'))
    with pytest.raises(ValueError, match='未能显示主窗口'):
        hub.open_tool('endfield')
    assert hub.store.runs() == []


def test_permission_helper_only_runs_after_access_denied(hub, monkeypatch):
    monkeypatch.setattr('game_hub.adapters.tool_processes', lambda _: [SimpleNamespace(pid=123)])
    def denied(_): raise PermissionError('fixture')
    monkeypatch.setattr('game_hub.tool_windows.show_existing', denied)
    calls = []
    monkeypatch.setattr('game_hub.tool_windows.restore_elevated', lambda root: calls.append(root) or True)
    monkeypatch.setattr('game_hub.catalog.subprocess.Popen', lambda *a, **k: pytest.fail('must not duplicate'))
    assert hub.open_tool('endfield')['reused'] is True
    assert calls == [hub.catalog.root] and hub.store.runs() == []
    def cancelled(_): raise ValueError('已取消 Windows 权限确认')
    monkeypatch.setattr('game_hub.tool_windows.restore_elevated', cancelled)
    with pytest.raises(ValueError, match='已取消'):
        hub.open_tool('endfield')


def test_hidden_main_window_is_restored_instead_of_visible_event_helper(monkeypatch):
    import ctypes
    from game_hub.tool_windows import show_existing
    # Reproduce MaaEnd/Tauri: visible untitled event window, hidden titled main,
    # plus titled IME/tray helpers that must never become the selected window.
    visible = {1: True, 2: False, 3: False, 4: True, 5: True}
    owner = {1: 0, 2: 0, 3: 0, 4: 1, 5: 0}
    titles = {1: 0, 2: 14, 3: 4, 4: 12, 5: 12}
    styles = {1: 0x80800a0, 2: 0x40110, 3: 0x80, 4: 0, 5: 0x40000}
    def pid(window, pointer): pointer._obj.value = 999 if window == 5 else 123
    def enum(callback, _):
        for window in visible:
            if not callback(window, 0): break
        return True
    def restore(window, _): visible[window] = True;return True
    api = SimpleNamespace(
        GetWindowThreadProcessId=Mock(side_effect=pid), GetWindowTextLengthW=Mock(side_effect=lambda h: titles[h]),
        GetWindowTextW=Mock(), GetWindowLongW=Mock(side_effect=lambda h, _: styles[h]),
        GetWindow=Mock(side_effect=lambda h, _: owner[h]), IsWindowVisible=Mock(side_effect=lambda h: visible[h]),
        IsIconic=Mock(return_value=False), ShowWindowAsync=Mock(side_effect=restore),
        SetForegroundWindow=Mock(return_value=True), EnumWindows=Mock(side_effect=enum))
    monkeypatch.setattr(ctypes, 'WinDLL', lambda *a, **k: api)
    assert show_existing([SimpleNamespace(pid=123)]) is True
    api.ShowWindowAsync.assert_called_once_with(2, 9)
    api.SetForegroundWindow.assert_called_once_with(2)


def test_restore_entry_branches_before_desktop_or_mcp(monkeypatch):
    import multiprocessing
    import runpy
    import sys
    calls = []
    monkeypatch.setattr(multiprocessing, 'freeze_support', lambda: calls.append('freeze'))
    monkeypatch.setattr('game_hub.tool_windows.restore_main', lambda: calls.append('restore'))
    monkeypatch.setattr(sys, 'argv', ['GameDailyHub.exe', '--restore-maa-window', 'fixture'])
    runpy.run_path(str(Path(__file__).resolve().parents[1]/'desktop_entry.py'), run_name='__main__')
    assert calls == ['freeze', 'restore']


def test_queued_job_blocks_opening_all_tools(hub, profile, monkeypatch):
    hub.submit(profile['id'], 'queued')
    monkeypatch.setattr('game_hub.catalog.Catalog.open_gui', lambda _: pytest.fail('must not start'))
    for game in ['endfield', 'starrail', 'zzz']:
        with pytest.raises(Conflict):
            hub.open_tool(game)


def test_rest_open_does_not_submit_daily(hub, monkeypatch):
    monkeypatch.setattr('game_hub.catalog.Catalog.open_gui', lambda _: {'pid': 123, 'message': 'opened'})
    with TestClient(create_app(hub.store.directory, start_worker=False)) as client:
        assert client.post('/api/tools/endfield/open').json()['pid'] == 123
        assert client.get('/api/runs').json() == []
        assert client.post('/api/tools/invalid/open').status_code == 400


def test_cleanup_keeps_in_use_and_unrelated_directories(tmp_path, monkeypatch):
    parent = tmp_path / 'desktop'
    current = parent / 'GameDailyHub-v0.4.0'
    in_use = parent / 'GameDailyHub-v0.3.1'
    old = parent / 'GameDailyHub-v0.2.0'
    unrelated = parent / 'my-files'
    future = parent / 'GameDailyHub-v0.5.0'
    for path in [current, in_use, old, unrelated, future]:
        path.mkdir(parents=True)
        (path / 'keep').write_text('fixture')
    monkeypatch.setattr('game_hub.maintenance.psutil.process_iter', lambda attrs: [
        SimpleNamespace(info={'name': 'GameDailyHubMCP.exe', 'exe': str(in_use / 'GameDailyHubMCP.exe')})])
    assert cleanup_releases(current) == [old.name]
    assert current.is_dir() and in_use.is_dir() and unrelated.is_dir() and future.is_dir()
    monkeypatch.setattr('game_hub.maintenance.psutil.process_iter', lambda attrs: [])
    assert cleanup_releases(current) == [in_use.name]


def test_a_saved_onedragon_profile_is_refused_and_queued_ones_start_nothing(hub, tmp_path):
    from game_hub.worker import RemovedAdapter, execute_one
    legacy = hub.store.save_profile({'id': 'od', 'name': '一条龙', 'tasks': [{'id': 'daily', 'name': 'daily', 'label': '日常'}]},
                                    'fixture', 60, True, game='zzz')
    with pytest.raises(ValueError, match='一条龙配置已移除'):
        hub.submit(legacy['id'])
    queued = hub.store.submit(legacy, {'engine': 'onedragon'}, None)[0]
    execute_one(hub.store, RemovedAdapter(), hub.store.claim(), lambda: False)
    assert hub.store.run(queued['id'])['status'] == 'needs_attention'
    assert hub.open_tool('zzz')['reused'] is True
