"""The one-file update package, run for real through cmd.exe and PowerShell against a throwaway install folder."""
import importlib.util
import json
import os
import socket
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('package_update', ROOT / 'scripts' / 'package-update.py')
package_update = importlib.util.module_from_spec(spec)
spec.loader.exec_module(package_update)

OLD_CLIENT = '@echo off\r\nstart "" "%~dp0versions\\GameDailyHub-v1.0.1\\GameDailyHub.exe" %*\r\n'
NEW_CLIENT = '@echo off\r\nstart "" "%~dp0versions\\GameDailyHub-v1.0.2\\GameDailyHub.exe" %*\r\n'
FAKE_CLIENT = r'''
import json, pathlib, sys, threading, time
from http.server import BaseHTTPRequestHandler, HTTPServer
data, overview = pathlib.Path(sys.argv[1]), json.loads(sys.argv[3])
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({'service_id': 'game-daily-hub'} if self.path.endswith('/health') else overview).encode()
        self.send_response(200); self.send_header('Content-Type', 'application/json'); self.end_headers()
        self.wfile.write(body)
    def log_message(self, *_): pass
server = HTTPServer(('127.0.0.1', int(sys.argv[2])), Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
(data / 'ready').write_text('x')
end = time.time() + 60
while time.time() < end:
    if (data / 'desktop.quit').exists():
        try:
            (data / 'desktop.quit').unlink()
        except PermissionError:  # still being written (CI 2026-12-05); the real client retries the same way
            time.sleep(.1)
            continue
        sys.exit(0)
    time.sleep(.1)
'''


@pytest.fixture
def package(tmp_path):
    release = tmp_path / 'release.zip'
    prefix = 'FeiyingDailyHub/versions/GameDailyHub-v1.0.2/'
    with zipfile.ZipFile(release, 'w', zipfile.ZIP_DEFLATED) as zf:
        zf.writestr('FeiyingDailyHub/client.cmd', NEW_CLIENT)
        zf.writestr('FeiyingDailyHub/mcp.cmd', 'new mcp')
        zf.writestr('FeiyingDailyHub/README.txt', 'not installed by an update')
        zf.writestr('FeiyingDailyHub/client.ico', b'new icon')
        zf.writestr(prefix + 'GameDailyHub.exe', 'new exe')
        zf.writestr(prefix + '_internal/模块/数据.bin', b'\x00\xffbinary')
    out = tmp_path / 'out'
    out.mkdir()
    return package_update.build(release, '1.0.2', out)


@pytest.fixture
def install(tmp_path):
    root = tmp_path / '安装 目录' / 'FeiyingDailyHub'
    old = root / 'versions' / 'GameDailyHub-v1.0.1'
    old.mkdir(parents=True)
    (old / 'GameDailyHub.exe').write_text('old exe')
    (root / 'client.cmd').write_bytes(OLD_CLIENT.encode('ascii'))
    (root / 'mcp.cmd').write_text('old mcp')
    (root / 'data').mkdir()
    (root / 'data' / 'hub.sqlite3').write_bytes(b'saved records')
    (root / 'data' / 'plain-avatar.png').write_bytes(b'avatar')
    return root


def run_package(package, root):
    env = {**os.environ, 'FEIYING_UPDATE_TEST': '1', 'FEIYING_UPDATE_ROOT': str(root)}
    return subprocess.run(['cmd.exe', '/c', str(package)], env=env, capture_output=True, timeout=120)


def assert_untouched(root):
    assert (root / 'client.cmd').read_bytes() == OLD_CLIENT.encode('ascii')
    assert not (root / 'versions' / 'GameDailyHub-v1.0.2').exists()
    assert not (root / 'versions' / 'GameDailyHub-v1.0.2.installing').exists()
    assert not list(root.glob('*.tmp.zip'))
    assert not (root / 'client.ico').exists()


def assert_updated(root):
    new = root / 'versions' / 'GameDailyHub-v1.0.2'
    assert (new / 'GameDailyHub.exe').read_text() == 'new exe'
    assert (new / '_internal' / '模块' / '数据.bin').read_bytes() == b'\x00\xffbinary'
    assert (root / 'client.cmd').read_bytes() == NEW_CLIENT.encode('ascii')
    assert (root / 'mcp.cmd').read_text() == 'new mcp'
    # The current version stays in place and saved data is not touched; nothing else lands in the folder.
    assert (root / 'versions' / 'GameDailyHub-v1.0.1' / 'GameDailyHub.exe').read_text() == 'old exe'
    assert (root / 'data' / 'hub.sqlite3').read_bytes() == b'saved records'
    assert (root / 'data' / 'plain-avatar.png').read_bytes() == b'avatar'
    assert (root / 'client.ico').read_bytes() == b'new icon'
    assert sorted(p.name for p in root.iterdir()) == ['client.cmd', 'client.ico', 'data', 'mcp.cmd', 'versions']
    backups = list((root / 'data' / 'config-backups').glob('update-v1.0.2-before-*'))
    assert len(backups) == 1 and (backups[0] / 'hub.sqlite3').read_bytes() == b'saved records'


def start_client(root, overview):
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        port = probe.getsockname()[1]
    process = subprocess.Popen([sys.executable, '-c', FAKE_CLIENT, str(root / 'data'), str(port), json.dumps(overview)])
    deadline = time.time() + 20
    while not (root / 'data' / 'ready').exists():
        assert time.time() < deadline
        time.sleep(.05)
    (root / 'data' / 'desktop.json').write_text(json.dumps({'pid': process.pid, 'port': port, 'ready': True}))
    return process


def test_installs_beside_the_current_version_and_keeps_saved_data(package, install):
    result = run_package(package, install)
    assert result.returncode == 0, result.stdout.decode('utf-8', 'replace')
    assert_updated(install)


def test_an_idle_client_is_asked_to_quit_first(package, install):
    client = start_client(install, {'runs': [{'status': 'succeeded'}]})
    try:
        result = run_package(package, install)
        assert result.returncode == 0, result.stdout.decode('utf-8', 'replace')
        assert client.wait(timeout=10) == 0
        assert_updated(install)
    finally:
        client.kill()


@pytest.mark.parametrize('overview', [{'runs': [{'status': 'running'}]}, {'runs': [{'status': 'queued'}]},
                                      {'runs': [], 'autorun_pending': {'deadline': 1}},
                                      {'runs': [], 'shutdown_pending': {'deadline': 1}}])
def test_a_busy_client_is_left_alone(package, install, overview):
    client = start_client(install, overview)
    try:
        assert run_package(package, install).returncode == 1
        assert client.poll() is None
        assert not (install / 'data' / 'desktop.quit').exists()
        assert_untouched(install)
    finally:
        client.kill()


def test_a_marker_left_by_a_crash_does_not_block_the_update(package, install):
    (install / 'data' / 'desktop.json').write_text(json.dumps({'pid': os.getpid(), 'port': 9, 'ready': True}))
    assert run_package(package, install).returncode == 0
    assert_updated(install)


def test_the_same_or_a_newer_version_is_not_replaced(package, install):
    newer = OLD_CLIENT.replace('1.0.1', '1.0.2').encode('ascii')
    (install / 'client.cmd').write_bytes(newer)
    assert run_package(package, install).returncode == 0
    assert (install / 'client.cmd').read_bytes() == newer
    assert not (install / 'versions' / 'GameDailyHub-v1.0.2').exists()


def test_a_damaged_package_changes_nothing(package, install):
    damaged = bytearray(package.read_bytes())
    damaged[-40] ^= 0xFF
    package.write_bytes(damaged)
    assert run_package(package, install).returncode == 1
    assert_untouched(install)


def test_a_folder_that_is_not_an_install_is_refused(package, tmp_path):
    other = tmp_path / 'other'
    other.mkdir()
    assert run_package(package, other).returncode == 1
    assert not list(other.iterdir())


SHARED = b'\x00' * 64 + b'same packaged code' * 20


@pytest.fixture
def lite(tmp_path):
    def release(version, files):
        path = tmp_path / f'release-{version}.zip'
        with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as zf:
            zf.writestr('FeiyingDailyHub/client.cmd', NEW_CLIENT if version == '1.0.2' else OLD_CLIENT)
            zf.writestr('FeiyingDailyHub/mcp.cmd', 'new mcp' if version == '1.0.2' else 'old mcp')
            zf.writestr('FeiyingDailyHub/client.ico', b'icon')
            for name, body in files.items():
                zf.writestr(f'FeiyingDailyHub/versions/GameDailyHub-v{version}/{name}', body)
        return path
    old = {'GameDailyHub.exe': b'old window' + SHARED, 'GameDailyHubMCP.exe': b'old console' + SHARED,
           '_internal/模块/数据.bin': b'\x00\xffunchanged', '_internal/old.js': b'removed'}
    new = {'GameDailyHub.exe': b'new window' + SHARED[:-1] + b'!', 'GameDailyHubMCP.exe': b'new console' + SHARED[:-1] + b'!',
           '_internal/模块/数据.bin': b'\x00\xffunchanged', '_internal/new.js': b'added'}
    out = tmp_path / 'out'
    out.mkdir()
    payload = out / 'lite.zip'
    changed = package_update.lite_zip(release('1.0.2', new), '1.0.2', [release('1.0.1', old)], payload, min_shared=64)
    assert changed == ['GameDailyHub.exe', 'GameDailyHubMCP.exe', '_internal/new.js']
    with zipfile.ZipFile(payload) as zf:
        shipped = {info.filename: zf.read(info) for info in zf.infolist()}
    assert shipped['FeiyingDailyHub/versions/GameDailyHub-v1.0.2/GameDailyHub.exe'] == b'new window'
    assert shipped['FeiyingDailyHub/client.ico'] == b'icon'  # the root icon ships even when unchanged
    assert '_internal/模块/数据.bin' not in ''.join(shipped)
    return package_update.build(payload, '1.0.2', out), old, new


def lite_install(tmp_path, files):
    root = tmp_path / '安装 目录' / 'FeiyingDailyHub'
    for name, body in files.items():
        path = root / 'versions' / 'GameDailyHub-v1.0.1' / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
    (root / 'client.cmd').write_bytes(OLD_CLIENT.encode('ascii'))
    (root / 'mcp.cmd').write_text('old mcp')
    (root / 'data').mkdir()
    (root / 'data' / 'hub.sqlite3').write_bytes(b'saved records')
    return root


def test_lite_package_rebuilds_the_new_version_from_the_installed_one(lite, tmp_path):
    package, old, new = lite
    root = lite_install(tmp_path, old)
    result = run_package(package, root)
    assert result.returncode == 0, result.stdout.decode('utf-8', 'replace')
    folder = root / 'versions' / 'GameDailyHub-v1.0.2'
    assert {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob('*') if p.is_file()} == new
    assert (root / 'versions' / 'GameDailyHub-v1.0.1' / 'GameDailyHub.exe').read_bytes() == old['GameDailyHub.exe']
    assert (root / 'client.cmd').read_bytes() == NEW_CLIENT.encode('ascii')
    assert (root / 'client.ico').read_bytes() == b'icon'
    assert (root / 'data' / 'hub.sqlite3').read_bytes() == b'saved records'


@pytest.mark.parametrize('change', ['edited', 'missing'])
def test_lite_package_refuses_an_install_that_differs_from_its_base(lite, tmp_path, change):
    package, old, _ = lite
    files = dict(old)
    if change == 'edited':
        files['_internal/模块/数据.bin'] = b'\x00\xffedited!!!'
    else:
        files.pop('_internal/模块/数据.bin')
    root = lite_install(tmp_path, files)
    result = run_package(package, root)
    assert result.returncode == 1
    # The console code page decides the encoding: the system ANSI page, or UTF-8 under PowerShell 7 (CI).
    assert any('完整更新包' in result.stdout.decode(codec, 'replace') for codec in ('utf-8', 'mbcs'))
    assert_untouched(root)
