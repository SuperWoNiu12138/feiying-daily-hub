"""Runs the real client.cmd under cmd.exe, with stand-ins for schtasks, fltmc and the desktop exe."""
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from game_hub.release_layout import release_folder, write_launchers

CSC = Path(os.environ.get('WINDIR', r'C:\Windows')) / 'Microsoft.NET' / 'Framework64' / 'v4.0.30319' / 'csc.exe'
STAND_IN = r'''
using System; using System.IO; using System.Linq;
class P { static int Main(string[] a) {
  var d = AppDomain.CurrentDomain.BaseDirectory;
  var exe = System.Diagnostics.Process.GetCurrentProcess().MainModule.FileName;
  File.AppendAllText(Path.Combine(d, "calls.txt"), string.Join(" ", a) + "\r\n");
  var name = Path.GetFileNameWithoutExtension(exe).ToLower();
  if (name == "fltmc") return 1;
  if (name != "schtasks") return 0;
  var i = Array.IndexOf(a, "/tn");
  var xml = Path.Combine(d, a[i + 1] + ".xml");
  if (!File.Exists(xml)) return 1;
  if (a.Contains("/xml")) Console.Write(File.ReadAllText(xml));
  return 0;
} }
'''


@pytest.fixture(scope='module')
def stand_in(tmp_path_factory):
    if not CSC.is_file():
        pytest.skip('needs the .NET Framework C# compiler')
    folder = tmp_path_factory.mktemp('stand-in')
    (folder / 'stand_in.cs').write_text(STAND_IN, encoding='ascii')
    subprocess.run([str(CSC), '/nologo', f'/out:{folder / "stand_in.exe"}', str(folder / 'stand_in.cs')], check=True,
                   capture_output=True)
    return folder / 'stand_in.exe'


@pytest.fixture
def install(stand_in, tmp_path):
    fakes = tmp_path / 'fakes'
    fakes.mkdir()
    shutil.copy(stand_in, fakes / 'schtasks.exe')
    shutil.copy(stand_in, fakes / 'fltmc.exe')
    root = tmp_path / 'Feiying Hub'
    release = root / release_folder('9.9.9')
    release.mkdir(parents=True)
    shutil.copy(stand_in, release / 'GameDailyHub.exe')
    write_launchers(root, '9.9.9')
    return root, release, fakes


def task(fakes, name, client):
    (fakes / f'{name}.xml').write_text(f'<Arguments>--headless cmd.exe /c ""{client}""</Arguments>', encoding='ascii')


def run_client(root, fakes, *args):
    env = {**os.environ, 'PATH': f'{fakes};{os.environ["PATH"]}'}
    subprocess.run(['cmd', '/c', str(root / 'client.cmd'), *args], env=env, check=True, capture_output=True)


def exe_calls(release):
    # `start` does not wait, so give the stand-in a moment before concluding anything.
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if (release / 'calls.txt').is_file():
            return (release / 'calls.txt').read_text().splitlines()
        time.sleep(.05)
    return []


def schtasks_calls(fakes):
    return (fakes / 'calls.txt').read_text().splitlines()


def test_task_of_a_deleted_folder_does_not_swallow_the_start(install):
    root, release, fakes = install
    task(fakes, 'GameDailyHub', r'D:\deleted\FeiyingDailyHub\client.cmd')
    run_client(root, fakes)
    assert exe_calls(release) == ['']
    assert not any(call.startswith('/run') for call in schtasks_calls(fakes))


def test_task_of_this_folder_is_used_whatever_the_case(install):
    root, release, fakes = install
    task(fakes, 'GameDailyHub', str(root / 'client.cmd').upper())
    run_client(root, fakes)
    assert '/run /tn GameDailyHub' in schtasks_calls(fakes)
    assert not (release / 'calls.txt').exists()


def test_background_start_uses_its_own_task_and_flag(install):
    root, release, fakes = install
    task(fakes, 'GameDailyHub-Background', f'{root / "client.cmd"}" --background"')
    run_client(root, fakes, '--background')
    assert '/run /tn GameDailyHub-Background' in schtasks_calls(fakes)
    (fakes / 'GameDailyHub-Background.xml').unlink()
    run_client(root, fakes, '--background')
    assert exe_calls(release) == ['--background']


def test_no_task_starts_the_release_directly(install):
    root, release, fakes = install
    run_client(root, fakes)
    assert exe_calls(release) == ['']
