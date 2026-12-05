from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from game_hub import elevation, launcher


def test_normal_mcp_launch_requests_uac_and_preserves_desktop_arguments(monkeypatch,tmp_path):
    calls=[]
    command=['C:/Hub/GameDailyHub.exe','--data-dir',str(tmp_path),'--port','17325','--background']
    monkeypatch.setattr(launcher,'desktop_command',lambda *_:command)
    monkeypatch.setattr(launcher,'is_admin',lambda:False)
    monkeypatch.setattr(launcher,'launch_elevated',lambda cmd,cwd:calls.append((cmd,cwd)))
    monkeypatch.setattr(launcher.subprocess,'Popen',lambda *a,**k:pytest.fail('must not launch medium process'))
    launcher.launch_desktop(tmp_path,17325)
    assert calls==[(command,tmp_path)]


def test_reuse_existing_admin_platform_has_no_uac_or_new_worker(monkeypatch,tmp_path):
    monkeypatch.setattr(launcher,'probe',lambda *_:{'worker_running':True,'elevated':True})
    monkeypatch.setattr(launcher,'launch_desktop',lambda *a,**k:pytest.fail('must reuse'))
    assert launcher.ensure_platform(directory=tmp_path)['started'] is False


def test_show_existing_admin_window_signals_without_repeated_uac(monkeypatch,tmp_path):
    from filelock import FileLock
    monkeypatch.setattr(launcher,'probe',lambda *_:{'worker_running':True,'elevated':True})
    monkeypatch.setattr(launcher,'launch_desktop',lambda *a,**k:pytest.fail('must not prompt again'))
    with FileLock(str(tmp_path/'desktop.lock')):
        assert launcher.ensure_platform(directory=tmp_path,show_window=True)['started'] is False
        assert (tmp_path/'desktop.show').is_file()


def test_existing_medium_platform_is_not_silently_reused_or_interrupted(monkeypatch,tmp_path):
    monkeypatch.setattr(launcher,'probe',lambda *_:{'worker_running':True,'elevated':False})
    monkeypatch.setattr(launcher,'launch_desktop',lambda *a,**k:pytest.fail('must not duplicate'))
    with pytest.raises(ValueError,match='未以管理员'):
        launcher.ensure_platform(directory=tmp_path)


def test_uac_cancel_is_explicit_and_no_fallback_to_medium(monkeypatch,tmp_path):
    import ctypes
    shell=SimpleNamespace(ShellExecuteW=Mock(return_value=5))
    monkeypatch.setattr(ctypes,'WinDLL',lambda *a,**k:shell)
    monkeypatch.setattr(ctypes,'get_last_error',lambda:1223)
    with pytest.raises(ValueError,match='已取消 Windows'):
        elevation.launch_elevated(['C:/Hub/App.exe','--data-dir',str(tmp_path)],tmp_path)
    shell.ShellExecuteW.assert_called_once()


def test_source_desktop_relaunches_once_with_original_arguments(monkeypatch,tmp_path):
    calls=[]
    monkeypatch.setattr(elevation,'is_admin',lambda:False)
    monkeypatch.setattr(elevation.sys,'frozen',False,raising=False)
    monkeypatch.setattr(elevation.sys,'executable','C:/Python/pythonw.exe')
    monkeypatch.setattr(elevation.sys,'argv',['C:/Hub/desktop_entry.py','--data-dir',str(tmp_path),'--port','17325'])
    monkeypatch.setattr(elevation,'launch_elevated',lambda cmd,cwd:calls.append(cmd))
    assert elevation.relaunch_desktop_if_needed() is True
    assert calls==[['C:/Python/pythonw.exe','C:/Hub/desktop_entry.py','--data-dir',str(tmp_path),'--port','17325']]
    monkeypatch.setattr(elevation,'is_admin',lambda:True)
    assert elevation.relaunch_desktop_if_needed() is False
    assert len(calls)==1


def test_installed_elevated_task_starts_the_default_platform_without_uac(monkeypatch, tmp_path):
    started, prompted = [], []
    monkeypatch.setattr(launcher, 'is_admin', lambda: False)
    monkeypatch.setattr(launcher, 'default_data_dir', lambda: tmp_path)
    monkeypatch.setattr(launcher, 'launch_elevated', lambda cmd, cwd: prompted.append(cmd))
    monkeypatch.setattr(launcher, 'run_elevated_task', lambda background: started.append(background))
    monkeypatch.setattr(launcher, 'elevated_task_installed', lambda background=False: True)
    launcher.launch_desktop(tmp_path, 17321, background=True)
    launcher.launch_desktop(tmp_path, 17321, background=False)
    assert started == [True, False] and prompted == []
    # A custom data directory/port is not what the task starts: keep the standard UAC path.
    launcher.launch_desktop(tmp_path, 17325)
    launcher.launch_desktop(tmp_path / 'other', 17321)
    assert len(prompted) == 2 and started == [True, False]
    monkeypatch.setattr(launcher, 'elevated_task_installed', lambda background=False: False)
    launcher.launch_desktop(tmp_path, 17321)
    assert len(prompted) == 3


def task_query(client):
    stdout = f'<Arguments>--headless cmd.exe /c ""{client}""</Arguments>'.encode('oem')
    return lambda *a: SimpleNamespace(returncode=0, stdout=stdout)


def test_elevated_task_query_and_run_use_schtasks(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(elevation.os, 'name', 'nt')
    monkeypatch.setattr(elevation, 'install_root', lambda: tmp_path)
    answer = task_query(tmp_path / 'client.cmd')
    monkeypatch.setattr(elevation, '_schtasks', lambda *a: calls.append(a) or answer())
    assert elevation.elevated_task_installed(True)
    elevation.run_elevated_task(False)
    assert calls == [('/query', '/tn', 'GameDailyHub-Background', '/xml'), ('/run', '/tn', 'GameDailyHub')]
    monkeypatch.setattr(elevation, '_schtasks', lambda *a: SimpleNamespace(returncode=1, stdout=b''))
    assert not elevation.elevated_task_installed()
    with pytest.raises(ValueError, match='计划任务'):
        elevation.run_elevated_task()


def test_task_of_another_install_folder_does_not_count(monkeypatch, tmp_path):
    monkeypatch.setattr(elevation.os, 'name', 'nt')
    monkeypatch.setattr(elevation, 'install_root', lambda: tmp_path / 'new')
    monkeypatch.setattr(elevation, '_schtasks', task_query(tmp_path / 'old' / 'client.cmd'))
    assert not elevation.elevated_task_installed()
    monkeypatch.setattr(elevation, '_schtasks', task_query(str(tmp_path / 'new' / 'client.cmd').upper()))
    assert elevation.elevated_task_installed()


def test_task_xml_has_no_trigger_and_runs_the_launcher_elevated(monkeypatch, tmp_path):
    created = []
    monkeypatch.setattr(elevation, 'is_admin', lambda: True)
    monkeypatch.setattr(elevation, 'elevated_task_installed', lambda background=False: bool(created))
    def schtasks(*args):
        if args[0] == '/create':
            created.append((args[2], Path(args[4]).read_text(encoding='utf-16')))
        return SimpleNamespace(returncode=0)
    monkeypatch.setattr(elevation, '_schtasks', schtasks)
    assert elevation.set_elevated_tasks(True, tmp_path / 'client.cmd') == {'enabled': True}
    names = [name for name, _ in created]
    assert names == ['GameDailyHub', 'GameDailyHub-Background']
    for name, xml in created:
        assert '<Triggers />' in xml and '<RunLevel>HighestAvailable</RunLevel>' in xml
        assert str(tmp_path / 'client.cmd') in xml
        assert ('--background' in xml) == (name == 'GameDailyHub-Background')
    monkeypatch.setattr(elevation, 'is_admin', lambda: False)
    with pytest.raises(ValueError, match='管理员'):
        elevation.set_elevated_tasks(True, tmp_path / 'client.cmd')
