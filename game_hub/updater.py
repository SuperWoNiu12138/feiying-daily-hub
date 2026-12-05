"""In-app update from GitHub Releases: check, download + verify, then install into versions/ and restart.

Every download is verified twice before anything is unpacked: the release's SHA256SUMS must carry a
valid Ed25519 signature from the project key embedded below, and the zip must match that checksum.
Installing never interrupts a task, keeps <root>/data, and leaves the previous release folder in place."""
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import zipfile
from pathlib import Path

import httpx

from .paths import install_root
from .release_layout import RELEASE_PREFIX, VERSIONS, installed_versions, write_launchers
from .version import VERSION

REPOSITORY = 'SuperWoNiu12138/feiying-daily-hub'
RELEASES_URL = f'https://github.com/{REPOSITORY}/releases'
# Public half of the release signing key (private half lives only in the repository's Actions secret).
PUBLIC_KEY = 'lkzk6TZ3+ovogIWc5PmYmEyAOmBKpqqkS2PyX/uU/DU='
TOP = 'FeiyingDailyHub'

_lock = threading.Lock()
_state = {'phase': 'idle', 'message': '', 'downloaded': 0, 'total': 0, 'latest': None}


def parse_version(text):
    match = re.fullmatch(r'v?(\d+)\.(\d+)\.(\d+)', (text or '').strip())
    if not match:
        raise ValueError(f'无法识别的版本号：{text}')
    return tuple(int(part) for part in match.groups())


def can_self_update():
    """Only a published install (<root>/versions/...) updates itself; this checkout uses release-switch."""
    return (install_root() / VERSIONS).is_dir()


def status():
    with _lock:
        return {**_state, 'current': VERSION, 'self_update': can_self_update(), 'releases_url': RELEASES_URL,
                'sources': [label for label, _ in SOURCES]}


def _set(**values):
    with _lock:
        _state.update(values)


AUTO_CHECK_SECONDS = 1800
# A source slower than this after the first seconds is abandoned for the next one (except the last).
SLOW_BYTES_PER_SECOND = 300 * 1024
SLOW_AFTER_SECONDS = 15


class SlowSource(Exception):
    pass


def _now():
    import time
    return time.monotonic()
# GitHub first; when it cannot be reached, public GitHub download mirrors. Every byte from any source is
# accepted only after the project signature and checksum verify, so a mirror cannot alter an update.
SOURCES = (('GitHub', ''), ('ghfast 镜像', 'https://ghfast.top/'), ('gh-proxy 镜像', 'https://gh-proxy.com/'))


def _client():
    return httpx.Client(timeout=httpx.Timeout(20, connect=8), follow_redirects=True,
                        headers={'User-Agent': 'FeiyingDailyHub'})


def verify_signature(sums: bytes, signature: bytes):
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    try:
        Ed25519PublicKey.from_public_bytes(base64.b64decode(PUBLIC_KEY)).verify(base64.b64decode(signature.strip()), sums)
    except (InvalidSignature, ValueError) as exc:
        raise ValueError('更新包签名校验失败，已拒绝安装') from exc


def verify(sums: bytes, signature: bytes, archive: Path):
    verify_signature(sums, signature)
    expected = {}
    for line in sums.decode('ascii').splitlines():
        digest, _, name = line.partition('  ')
        expected[name.strip()] = digest.strip()
    digest = hashlib.sha256()
    with archive.open('rb') as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b''):
            digest.update(chunk)
    if expected.get(archive.name) != digest.hexdigest():
        raise ValueError('更新包校验值不符（下载不完整或被修改），已拒绝安装')


def _latest_from(client, prefix):
    """Signed SHA256SUMS of the latest release names its zip, and so the version; works through mirrors."""
    base = f'{prefix}https://github.com/{REPOSITORY}/releases/latest/download/'
    sums = client.get(base + 'SHA256SUMS').raise_for_status().content
    signature = client.get(base + 'SHA256SUMS.sig').raise_for_status().content
    verify_signature(sums, signature)
    match = re.search(rf'^[0-9a-f]{{64}}  ({TOP}-v(\d+\.\d+\.\d+)-win-x64\.zip)$', sums.decode('ascii'), re.M)
    if not match:
        raise ValueError('最新版本的校验文件格式不正确')
    return match.group(1), match.group(2), sums, signature


def _notes(client, tag):
    """Release notes come from the API when reachable within its quota; updating never depends on them."""
    try:
        response = client.get(f'https://api.github.com/repos/{REPOSITORY}/releases/tags/{tag}',
                              headers={'Accept': 'application/vnd.github+json'}, timeout=8)
        return response.json().get('body') or '' if response.status_code == 200 else ''
    except (httpx.HTTPError, ValueError):
        return ''


def check(client=None, *, force=True):
    """Find the latest release (GitHub, then mirrors). Automatic checks reuse an answer for 30 minutes."""
    import time
    with _lock:
        cached = _state.get('latest')
        fresh = cached and time.monotonic() - _state.get('checked_at', 0) < AUTO_CHECK_SECONDS
    if fresh and not force:
        return status()
    owns = client is None
    client = client or _client()
    found, signature_failed = None, False
    try:
        for label, prefix in SOURCES:
            try:
                found = (label, prefix, *_latest_from(client, prefix))
                break
            except httpx.HTTPError:
                continue
            except ValueError as exc:
                signature_failed = signature_failed or '签名' in str(exc)
                continue
        if not found:
            raise ValueError('更新信息签名校验失败，已忽略' if signature_failed else
                             '无法连接 GitHub 或下载镜像检查更新，请稍后再试')
        label, prefix, name, version, sums, signature = found
        notes = _notes(client, 'v' + version)
    finally:
        if owns:
            client.close()
    latest = {'version': version, 'notes': notes, 'url': f'{RELEASES_URL}/tag/v{version}', 'name': name,
              'newer': parse_version(version) > parse_version(VERSION), 'source': label,
              'sums': sums.decode('ascii'), 'signature': signature.decode('ascii')}
    _set(latest=latest, checked_at=time.monotonic())
    return status()


def source_labels():
    return [label for label, _ in SOURCES]


def download(data_dir: Path, client=None, prefer=None):
    """Blocking download + verification. Tries the preferred source (else the one that answered the check)
    first; an unreachable, too slow (except the last) or unverifiable source is skipped, never installed."""
    latest = (status().get('latest') or {})
    if not latest.get('newer'):
        raise ValueError('当前已是最新版本')
    name, sums, signature = latest['name'], latest['sums'].encode('ascii'), latest['signature'].encode('ascii')
    verify_signature(sums, signature)
    folder = Path(data_dir) / 'updates'
    folder.mkdir(parents=True, exist_ok=True)
    archive = folder / name
    partial = archive.with_suffix('.part')
    first = prefer if prefer in source_labels() else latest.get('source')
    order = sorted(SOURCES, key=lambda source: source[0] != first)
    owns = client is None
    client = client or _client()
    try:
        for index, (label, prefix) in enumerate(order):
            last = index == len(order) - 1
            url = f'{prefix}https://github.com/{REPOSITORY}/releases/download/v{latest["version"]}/{name}'
            try:
                with client.stream('GET', url, timeout=httpx.Timeout(60, connect=8)) as response:
                    response.raise_for_status()
                    total = int(response.headers.get('content-length') or 0)
                    _set(phase='downloading', total=total, downloaded=0,
                         message=f'正在通过 {label} 下载 v{latest["version"]}')
                    started, received = _now(), 0
                    with partial.open('wb') as handle:
                        for chunk in response.iter_bytes(1 << 20):
                            handle.write(chunk)
                            received += len(chunk)
                            with _lock:
                                _state['downloaded'] += len(chunk)
                            elapsed = _now() - started
                            # A finished download is kept however slow; only an unfinished one moves on.
                            if (not last and total and received < total and elapsed >= SLOW_AFTER_SECONDS
                                    and received / elapsed < SLOW_BYTES_PER_SECOND):
                                raise SlowSource()
                partial.replace(archive)
                verify(sums, signature, archive)
            except (httpx.HTTPError, ValueError, SlowSource) as exc:
                partial.unlink(missing_ok=True)
                archive.unlink(missing_ok=True)
                if isinstance(exc, SlowSource):
                    _set(message=f'{label} 速度太慢，换下一条线路')
                continue
            _set(phase='ready', message=f'v{latest["version"]} 已通过 {label} 下载并通过校验，可以安装', archive=str(archive))
            return status()
    finally:
        if owns:
            client.close()
    raise ValueError('下载更新失败（GitHub 与镜像都不可用或校验未通过），请检查网络后重试')


def start_download(data_dir: Path, prefer=None):
    if status()['phase'] == 'downloading':
        return status()

    def run():
        try:
            download(data_dir, prefer=prefer)
        except Exception as exc:  # surfaced to the UI as the failure reason
            _set(phase='error', message=str(exc))
    _set(phase='downloading', message='正在准备下载', downloaded=0, total=0)
    threading.Thread(target=run, name='update-download', daemon=True).start()
    return status()


def install(store, data_dir: Path):
    if not can_self_update():
        raise ValueError('开发版请用发布脚本切换版本；只有下载安装的版本支持应用内更新')
    current = status()
    archive = Path(current.get('archive') or '')
    if current['phase'] != 'ready' or not archive.is_file():
        raise ValueError('请先下载并校验更新')
    if any(r['status'] in ('queued', 'running', 'cancelling') for r in store.runs(20)):
        raise ValueError('有任务正在排队或执行，请等它结束后再安装更新')
    version = current['latest']['version']
    root = install_root()
    target = root / VERSIONS / f'{RELEASE_PREFIX}{version}'
    prefix = f'{TOP}/{VERSIONS}/{RELEASE_PREFIX}{version}/'
    staging = target.with_name(target.name + '.installing')
    shutil.rmtree(staging, ignore_errors=True)
    with zipfile.ZipFile(archive) as zf:
        members = [m for m in zf.infolist() if m.filename.startswith(prefix) and not m.is_dir()]
        if not any(m.filename == prefix + 'GameDailyHub.exe' for m in members):
            raise ValueError('更新包结构不正确，未安装')
        for member in members:
            relative = Path(member.filename[len(prefix):])
            if relative.is_absolute() or '..' in relative.parts:
                raise ValueError('更新包含有不安全的路径，未安装')
            destination = staging / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(member) as source, destination.open('wb') as sink:
                shutil.copyfileobj(source, sink)
    if target.exists():
        shutil.rmtree(target)
    staging.rename(target)
    write_launchers(root, version)
    _restart_after_exit(root, data_dir)
    _set(phase='restarting', message=f'正在重启到 v{version}')
    return status()


# Automatic update (user switch, off by default): check and download in the background, install only while
# the platform is idle. The window defers it while it holds unsaved edits.
AUTO_SETTING = 'auto_update'
AUTO_READY_SECONDS = 60
_auto = {'ready_since': None, 'tried_at': None, 'defer_until': 0.0}


def auto_settings(store):
    saved = store.setting(AUTO_SETTING) or {}
    return {'enabled': bool(saved.get('enabled')), 'self_update': can_self_update(),
            'last': saved.get('last')}


def set_auto(store, enabled: bool):
    saved = store.setting(AUTO_SETTING) or {}
    store.set_setting(AUTO_SETTING, {**saved, 'enabled': bool(enabled)})
    return auto_settings(store)


def defer_auto(seconds=45):
    _auto['defer_until'] = max(_auto['defer_until'], _now() + seconds)


def busy_reason(store):
    """Why installing now would interrupt the user; '' when idle."""
    if any(r['status'] in ('queued', 'running', 'cancelling') for r in store.runs(20)):
        return '有任务正在排队或执行'
    if store.setting('autorun_pending'):
        return '开机自动执行正在倒计时'
    if any((store.setting('assist_control_' + game) or {}).get('enabled') for game in ('starrail', 'zzz')):
        return '装备实时辅助已开启'
    if _now() < _auto['defer_until']:
        return '窗口里有未保存的修改'
    return ''


def auto_tick(store, data_dir: Path):
    """One step of the automatic update; called about once a minute. Never raises."""
    if not auto_settings(store)['enabled'] or not can_self_update():
        _auto['ready_since'] = None
        return
    phase = status()['phase']
    if phase in ('downloading', 'restarting'):
        return
    try:
        if phase != 'ready':
            _auto['ready_since'] = None
            check(force=False)
            latest = status().get('latest') or {}
            # A failed download is retried with the next check, not in a loop.
            if not latest.get('newer') or (_auto['tried_at'] and _now() - _auto['tried_at'] < AUTO_CHECK_SECONDS):
                return
            _auto['tried_at'] = _now()
            download(data_dir)
            return
        _auto['ready_since'] = _auto['ready_since'] or _now()
        reason = busy_reason(store)
        if reason:
            _set(message=f'新版本已下载，{reason}，空闲后自动安装')
            return
        if _now() - _auto['ready_since'] < AUTO_READY_SECONDS:
            return
        version = status()['latest']['version']
        saved = store.setting(AUTO_SETTING) or {}
        store.set_setting(AUTO_SETTING, {**saved, 'last': {'from': VERSION, 'to': version}})
        install(store, data_dir)
    except Exception as exc:  # shown in 版本与更新; the next tick tries again
        _set(phase='error', message='自动更新：' + str(exc))


def _restart_after_exit(root: Path, data_dir: Path):
    """Quit this client normally, then start the new release once this process is gone (still elevated)."""
    marker = Path(data_dir) / 'desktop.json'
    try:
        pid = int(json.loads(marker.read_text(encoding='utf-8'))['pid'])
    except (OSError, ValueError, KeyError):
        pid = os.getpid()
    client = str(root / 'client.cmd').replace("'", "''")
    command = (f"Wait-Process -Id {pid} -Timeout 180 -ErrorAction SilentlyContinue; "
               f"Start-Process -FilePath '{client}' -WindowStyle Hidden")
    from .external_process import windows_powershell_env
    subprocess.Popen(['powershell.exe', '-NoProfile', '-WindowStyle', 'Hidden', '-Command', command],
                     env=windows_powershell_env(),
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS
                     | subprocess.CREATE_NEW_PROCESS_GROUP)
    (Path(data_dir) / 'desktop.quit').write_text('update to new release', encoding='ascii')


__all__ = ['check', 'start_download', 'install', 'status', 'installed_versions', 'RELEASES_URL']
