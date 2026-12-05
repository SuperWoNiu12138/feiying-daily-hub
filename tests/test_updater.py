"""In-app update: GitHub check, signed+checksummed download, install into versions/ keeping data/."""
import base64
import hashlib
import io
import zipfile
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from game_hub import release_layout, updater


@pytest.fixture
def key(monkeypatch):
    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    monkeypatch.setattr(updater, 'PUBLIC_KEY', base64.b64encode(public).decode())
    updater._state.update(phase='idle', message='', latest=None, downloaded=0, total=0)
    updater._state.pop('archive', None)
    return private


def release_zip(version, extra=None):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as zf:
        base = f'FeiyingDailyHub/versions/GameDailyHub-v{version}/'
        zf.writestr(base + 'GameDailyHub.exe', b'new exe')
        zf.writestr(base + '_internal/data.txt', b'payload')
        zf.writestr('FeiyingDailyHub/client.cmd', b'rem placeholder')
        for name, content in (extra or {}).items():
            zf.writestr(name, content)
    return buffer.getvalue()


REPO = '/SuperWoNiu12138/feiying-daily-hub'


def github(version, archive, private, *, tamper_sum=False, bad_sig=False, api_limited=False, down=(), tampered=(),
           seen=None):
    """GitHub plus its two download mirrors; a mirror URL is https://<mirror>/https://github.com/<path>."""
    name = f'FeiyingDailyHub-v{version}-win-x64.zip'
    digest = hashlib.sha256(archive).hexdigest()
    sums = f"{'0' * 64 if tamper_sum else digest}  {name}\n".encode()
    signature = base64.b64encode((Ed25519PrivateKey.generate() if bad_sig else private).sign(sums))
    files = {}
    for folder in (f'{REPO}/releases/latest/download/', f'{REPO}/releases/download/v{version}/'):
        files.update({folder + 'SHA256SUMS': sums, folder + 'SHA256SUMS.sig': signature})
    files[f'{REPO}/releases/download/v{version}/{name}'] = archive

    def handler(request):
        host, path = request.url.host, request.url.path
        if seen is not None:
            seen.append(host)
        if host in down:
            raise httpx.ConnectError('unreachable', request=request)
        if host == 'api.github.com':
            return httpx.Response(403, json={'message': 'rate limit'}) if api_limited else httpx.Response(200, json={'body': '修复若干问题'})
        if host in ('ghfast.top', 'gh-proxy.com'):
            path = path.removeprefix('/https://github.com').removeprefix('/https:/github.com')
        if path in files:
            body = files[path]
            if host in tampered and path.endswith('.zip'):
                body = body + b'tampered'
            return httpx.Response(200, content=body)
        return httpx.Response(404)
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_versions_compare_numerically():
    assert updater.parse_version('v1.10.0') > updater.parse_version('1.9.9')
    with pytest.raises(ValueError):
        updater.parse_version('latest')


def test_check_reads_the_signed_latest_checksum_even_when_the_api_is_limited(key, monkeypatch):
    monkeypatch.setattr(updater, 'VERSION', '1.0.0')
    result = updater.check(github('1.1.0', release_zip('1.1.0'), key))
    assert result['latest']['newer'] and result['latest']['version'] == '1.1.0'
    assert result['latest']['source'] == 'GitHub' and result['latest']['notes'] == '修复若干问题'
    limited = updater.check(github('1.1.0', release_zip('1.1.0'), key, api_limited=True))
    assert limited['latest']['newer'] and limited['latest']['notes'] == ''
    assert updater.check(github('1.0.0', release_zip('1.0.0'), key))['latest']['newer'] is False


def test_unreachable_github_falls_back_to_mirrors_in_order(key, monkeypatch, tmp_path):
    monkeypatch.setattr(updater, 'VERSION', '1.0.0')
    seen = []
    client = github('1.1.0', release_zip('1.1.0'), key, down=('github.com', 'api.github.com'), seen=seen)
    result = updater.check(client)
    assert result['latest']['source'] == 'ghfast 镜像' and result['latest']['version'] == '1.1.0'
    assert seen[0] == 'github.com' and 'ghfast.top' in seen
    assert updater.download(tmp_path, client)['phase'] == 'ready'
    client = github('1.1.0', release_zip('1.1.0'), key, down=('github.com', 'api.github.com', 'ghfast.top'))
    assert updater.check(client)['latest']['source'] == 'gh-proxy 镜像'


def test_a_mirror_serving_altered_bytes_is_skipped_never_installed(key, monkeypatch, tmp_path):
    monkeypatch.setattr(updater, 'VERSION', '1.0.0')
    client = github('1.1.0', release_zip('1.1.0'), key, down=('github.com',), tampered=('ghfast.top',))
    updater.check(client)
    result = updater.download(tmp_path, client)
    assert result['phase'] == 'ready' and 'gh-proxy' in result['message']


def test_no_reachable_source_reports_clearly(key, monkeypatch):
    monkeypatch.setattr(updater, 'VERSION', '1.0.0')
    client = github('1.1.0', release_zip('1.1.0'), key, down=('github.com', 'api.github.com', 'ghfast.top', 'gh-proxy.com'))
    with pytest.raises(ValueError, match='GitHub 或下载镜像'):
        updater.check(client)


def test_automatic_checks_reuse_a_recent_answer(key, monkeypatch):
    monkeypatch.setattr(updater, 'VERSION', '1.0.0')
    updater.check(github('1.1.0', release_zip('1.1.0'), key))
    unreachable = httpx.Client(transport=httpx.MockTransport(lambda request: pytest.fail('must reuse the cached answer')))
    assert updater.check(unreachable, force=False)['latest']['version'] == '1.1.0'


def install_root(tmp_path, monkeypatch):
    root = tmp_path / 'FeiyingDailyHub'
    (root / 'versions' / 'GameDailyHub-v1.0.0').mkdir(parents=True)
    (root / 'versions' / 'GameDailyHub-v1.0.0' / 'GameDailyHub.exe').write_bytes(b'old')
    (root / 'data').mkdir()
    (root / 'data' / 'hub.sqlite3').write_bytes(b'keep me')
    monkeypatch.setattr(updater, 'install_root', lambda: root)
    monkeypatch.setattr(updater, 'VERSION', '1.0.0')
    restarts = []
    monkeypatch.setattr(updater, '_restart_after_exit', lambda r, d: restarts.append(r))
    return root, restarts


def test_signed_download_installs_next_to_the_old_release_and_keeps_data(key, tmp_path, monkeypatch):
    root, restarts = install_root(tmp_path, monkeypatch)
    client = github('1.1.0', release_zip('1.1.0'), key)
    updater.check(client)
    assert updater.download(root / 'data', client)['phase'] == 'ready'
    store = SimpleNamespace(runs=lambda limit: [{'status': 'succeeded'}])
    assert updater.install(store, root / 'data')['phase'] == 'restarting'
    assert (root / 'versions' / 'GameDailyHub-v1.1.0' / '_internal' / 'data.txt').read_bytes() == b'payload'
    assert (root / 'versions' / 'GameDailyHub-v1.0.0' / 'GameDailyHub.exe').is_file()
    assert (root / 'data' / 'hub.sqlite3').read_bytes() == b'keep me'
    client_cmd = (root / 'client.cmd').read_text(encoding='ascii')
    assert 'versions\\GameDailyHub-v1.1.0\\GameDailyHub.exe' in client_cmd and 'schtasks /run' in client_cmd
    assert 'GameDailyHub-v1.1.0\\GameDailyHubMCP.exe' in (root / 'mcp.cmd').read_text(encoding='ascii')
    assert restarts == [root]


def test_bad_signature_is_ignored_and_bad_checksum_is_never_installed(key, tmp_path, monkeypatch):
    root, _ = install_root(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match='签名'):
        updater.check(github('1.1.0', release_zip('1.1.0'), key, bad_sig=True))
    client = github('1.1.0', release_zip('1.1.0'), key, tamper_sum=True)
    updater.check(client)
    with pytest.raises(ValueError, match='校验未通过'):
        updater.download(root / 'data', client)
    with pytest.raises(ValueError, match='请先下载'):
        updater.install(SimpleNamespace(runs=lambda limit: []), root / 'data')


def test_install_waits_for_tasks_and_rejects_unsafe_paths(key, tmp_path, monkeypatch):
    root, restarts = install_root(tmp_path, monkeypatch)
    evil = release_zip('1.1.0', {'FeiyingDailyHub/versions/GameDailyHub-v1.1.0/../../evil.txt': b'x'})
    client = github('1.1.0', evil, key)
    updater.check(client)
    updater.download(root / 'data', client)
    with pytest.raises(ValueError, match='任务'):
        updater.install(SimpleNamespace(runs=lambda limit: [{'status': 'running'}]), root / 'data')
    with pytest.raises(ValueError, match='不安全'):
        updater.install(SimpleNamespace(runs=lambda limit: []), root / 'data')
    assert not (root / 'evil.txt').exists() and restarts == []


def test_this_checkout_does_not_self_update(monkeypatch, tmp_path):
    monkeypatch.setattr(updater, 'install_root', lambda: tmp_path)
    assert updater.can_self_update() is False
    with pytest.raises(ValueError, match='开发版'):
        updater.install(SimpleNamespace(runs=lambda limit: []), tmp_path)


def test_launchers_refuse_a_missing_release(tmp_path):
    with pytest.raises(ValueError, match='缺少'):
        release_layout.write_launchers(tmp_path, '9.9.9')


def test_launchers_keep_a_fixed_path_icon_for_shortcuts(tmp_path):
    for version, icon in (('9.9.8', b'old icon'), ('9.9.9', b'new icon')):
        release = tmp_path / release_layout.release_folder(version)
        (release / '_internal' / 'assets').mkdir(parents=True)
        (release / 'GameDailyHub.exe').write_bytes(b'exe')
        (release / release_layout.ICON_SOURCE).write_bytes(icon)
        release_layout.write_launchers(tmp_path, version)
        assert (tmp_path / 'client.ico').read_bytes() == icon
    # A release without the icon still switches and leaves the last one in place.
    bare = tmp_path / release_layout.release_folder('9.9.10')
    bare.mkdir(parents=True)
    (bare / 'GameDailyHub.exe').write_bytes(b'exe')
    release_layout.write_launchers(tmp_path, '9.9.10')
    assert (tmp_path / 'client.ico').read_bytes() == b'new icon'
    assert 'GameDailyHub-v9.9.10' in (tmp_path / 'client.cmd').read_text(encoding='ascii')


def test_api_guards_external_links_risk_ack_and_onboarding(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from game_hub.app import create_app
    opened = []
    monkeypatch.setattr('game_hub.app.os.startfile', lambda url: opened.append(url), raising=False)
    app = create_app(tmp_path / 'data', start_worker=False)
    with TestClient(app) as client:
        assert client.post('/api/open-url', json={'url': 'https://example.com/x'}).status_code == 400
        assert client.post('/api/open-url', json={'url': 'https://maaend.com/'}).status_code == 200
        assert opened == ['https://maaend.com/']
        assert client.post('/api/elevated-task', json={'enabled': True}).status_code == 400
        assert client.get('/api/onboarding').json() == {'done': False}
        client.post('/api/onboarding')
        assert client.get('/api/onboarding').json() == {'done': True}


def slow_clock(monkeypatch, step):
    clock = [0]
    def now():
        clock[0] += step
        return clock[0]
    monkeypatch.setattr(updater, '_now', now)


def big_release(version):
    import os
    return release_zip(version, {'FeiyingDailyHub/versions/padding.bin': os.urandom(3 * 1024 * 1024)})


def test_a_too_slow_source_moves_on_and_the_last_one_always_finishes(key, monkeypatch, tmp_path):
    monkeypatch.setattr(updater, 'VERSION', '1.0.0')
    seen = []
    client = github('1.1.0', big_release('1.1.0'), key, seen=seen)
    updater.check(client)
    slow_clock(monkeypatch, 10)          # ~100 KB/s on every source
    result = updater.download(tmp_path, client)
    assert result['phase'] == 'ready' and 'gh-proxy' in result['message']
    assert {'github.com', 'ghfast.top', 'gh-proxy.com'} <= set(seen)


def test_a_fast_source_is_kept_and_a_preferred_source_goes_first(key, monkeypatch, tmp_path):
    monkeypatch.setattr(updater, 'VERSION', '1.0.0')
    seen = []
    client = github('1.1.0', big_release('1.1.0'), key, seen=seen)
    updater.check(client)
    slow_clock(monkeypatch, 0)           # instant: never slow
    assert 'GitHub' in updater.download(tmp_path, client)['message']
    updater._state['phase'] = 'idle'
    seen.clear()
    assert 'ghfast' in updater.download(tmp_path, client, prefer='ghfast 镜像')['message']
    assert seen[0] == 'ghfast.top'


def test_windows_powershell_never_inherits_powershell_7_module_paths(tmp_path, monkeypatch):
    # 2026-12-05: started from PowerShell 7, Windows PowerShell could not load its own modules (Get-FileHash).
    from game_hub import updater
    monkeypatch.setenv('PSModulePath', r'C:\Program Files\PowerShell\7\Modules')
    started = []
    monkeypatch.setattr(updater.subprocess, 'Popen', lambda command, **kwargs: started.append(kwargs))
    updater._restart_after_exit(tmp_path, tmp_path)
    env = started[0]['env']
    assert env and not any(key.upper() == 'PSMODULEPATH' for key in env) and 'PATH' in {k.upper() for k in env}
