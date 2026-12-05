"""Verify a built release, back up saved data, and switch the production client to it.

Usage: .venv/Scripts/python.exe scripts/switch_release.py <old-version> <new-version> [--check-only]

Never interrupts tasks: refuses while any run is queued/running/cancelling. An idle old client is
asked to quit through data/desktop.quit; with no client running (stale or missing marker) the new
release is started cold. The new client starts through the user-installed elevated task (started once more
when it exits without becoming ready) or else through standard Windows UAC (once).
"""
import argparse, hashlib, json, sqlite3, sys, time, types, zipfile
from datetime import datetime, timezone
from pathlib import Path

import httpx, pefile, psutil
from PyInstaller.archive.readers import CArchiveReader

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from game_hub.elevation import elevated_task_installed, launch_elevated, run_elevated_task
from game_hub.paths import data_identity
from game_hub.store import Store

DATA = ROOT / 'data'


def signature(code):
    return (code.co_code, code.co_names, code.co_varnames, code.co_freevars, code.co_cellvars,
            tuple(signature(c) if isinstance(c, types.CodeType) else c for c in code.co_consts))


def saved():
    store = Store(DATA)
    with store.connect() as db:
        settings = {r['key']: json.loads(r['value']) for r in db.execute('SELECT key,value FROM settings')}
        count = db.execute('SELECT count(*) FROM runs').fetchone()[0]
    return dict(settings=settings, profiles=store.profiles(), run_count=count)


def verify_release(release):
    """Frozen modules equal source, bundled assets/frontend equal source, manifests unchanged."""
    archive = CArchiveReader(str(release / 'GameDailyHub.exe')).open_embedded_archive('PYZ.pyz')
    modules = sorted(name for name in archive.toc if name == 'game_hub' or name.startswith('game_hub.'))
    native = {'game_hub.native.' + p.stem for p in (ROOT / 'game_hub/native').glob('*.py') if p.stem != '__init__'}
    assert native <= set(modules), sorted(native - set(modules))
    for name in modules:
        source = ROOT / Path(*name.split('.'))
        source = source / '__init__.py' if source.is_dir() else source.with_suffix('.py')
        assert signature(archive.extract(name)) == signature(compile(source.read_text(encoding='utf-8'), str(source), 'exec')), name
    assert zipfile.ZipFile(release / '_internal/base_library.zip').testzip() is None
    for folder in ('assets/native', 'frontend/dist'):
        for source in (ROOT / folder).rglob('*'):
            if source.is_file():
                assert source.read_bytes() == (release / '_internal' / source.relative_to(ROOT)).read_bytes(), str(source)
    for filename, level in [('GameDailyHub.exe', b'requireAdministrator'), ('GameDailyHubMCP.exe', b'asInvoker')]:
        pe = pefile.PE(str(release / filename))
        entries = [leaf.data.struct for entry in pe.DIRECTORY_ENTRY_RESOURCE.entries if entry.id == 24
                   for group in entry.directory.entries for leaf in group.directory.entries]
        assert any(level in pe.get_data(e.OffsetToData, e.Size) for e in entries), filename
    ocr = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (release / '_internal/assets/native/model/ocr').iterdir()}
    return modules, ocr


def release_processes(release):
    """PIDs of this release's desktop client and its worker (not the MCP EXE, which chat clients start)."""
    found = []
    for proc in psutil.process_iter(['exe']):
        try:
            exe = proc.info['exe'] and Path(proc.info['exe'])
            if exe and exe.name.lower() == 'gamedailyhub.exe' and exe.is_relative_to(release):
                found.append(proc.pid)
        except (psutil.Error, ValueError, OSError):
            pass
    return found


def wait_ready(ready, start, release, attempts):
    """Wait (3 minutes per start) until ready() returns the new client's health. A start whose processes all exited
    without becoming ready is started again, up to `attempts` starts in all; a client of the release that is still
    running is never started a second time (2026-11-24: v1.0.99's first start ended with 任务执行器启动失败)."""
    for attempt in range(attempts):
        if attempt:
            print('RETRY_START: the new client exited without becoming ready; starting it once more', flush=True)
            start()
        seen, gone_since = False, None
        for _ in range(900):
            health = ready()
            if health:
                return health
            alive = release_processes(release)
            seen = seen or bool(alive)
            if seen and not alive:
                gone_since = time.monotonic() if gone_since is None else gone_since
                if time.monotonic() - gone_since > 3:
                    break
            else:
                gone_since = None
            time.sleep(.2)
        if release_processes(release):
            raise RuntimeError('New platform not ready and still running; not started again. '
                               'Inspect the standard UAC prompt or data/desktop.log')
    raise RuntimeError(f'New platform did not start ({attempts} start(s)); see data/desktop.log')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('old')
    parser.add_argument('new')
    parser.add_argument('--check-only', action='store_true')
    args = parser.parse_args()
    release = ROOT / 'desktop' / f'GameDailyHub-v{args.new}'
    modules, ocr = verify_release(release)
    print(f'release verified: {len(modules)} modules, ocr {ocr}', flush=True)
    if args.check_only:
        return
    with httpx.Client(base_url='http://127.0.0.1:17321', trust_env=False, timeout=4) as c:
        listening = [x for x in psutil.net_connections(kind='tcp') if x.status == psutil.CONN_LISTEN and x.laddr.port == 17321]
        marker_path = DATA / 'desktop.json'
        marker = json.loads(marker_path.read_text(encoding='utf-8')) if marker_path.exists() else None
        cold = not listening and not (marker and psutil.pid_exists(marker['pid']))
        if not cold:
            health = c.get('/api/health').json()
            assert health['version'] == args.old and health['data_id'] == data_identity(DATA), health
            active = [r['id'] for r in c.get('/api/runs').json() if r['status'] in ('queued', 'running', 'cancelling')]
            assert not active, f'active tasks, not switching: {active}'
        before = saved()
        stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
        backup = DATA / 'config-backups' / f'{"cold" if cold else "idle"}-v{args.new}-before-{stamp}'
        Path(str(backup) + '.json').write_text(json.dumps(before, ensure_ascii=False, indent=2), encoding='utf-8')
        with sqlite3.connect(DATA / 'hub.sqlite3') as source, sqlite3.connect(str(backup) + '.sqlite3') as target:
            source.backup(target)
        with sqlite3.connect(str(backup) + '.sqlite3') as check:
            assert check.execute('pragma integrity_check').fetchone()[0] == 'ok'
        print('backup', backup, flush=True)
        if not cold:
            old = psutil.Process(marker['pid'])
            assert Path(old.exe()).is_relative_to(ROOT / f'desktop/GameDailyHub-v{args.old}')
            old_ids = [old.pid] + [p.pid for p in old.children(recursive=True) if p.name().lower() == 'gamedailyhub.exe']
            (DATA / 'desktop.quit').write_text(f'authorized idle upgrade {args.new}', encoding='ascii')
            for _ in range(150):
                if not any(psutil.pid_exists(pid) for pid in old_ids) and not marker_path.exists():
                    break
                time.sleep(.2)
            else:
                raise RuntimeError('Old client/worker did not exit; no new platform launched')
        if elevated_task_installed():
            # The user-installed elevated task starts client.cmd: point it at the new release first.
            client = ROOT / 'client.cmd'
            text = client.read_text(encoding='utf-8')
            client.write_text(text.replace(f'GameDailyHub-v{args.old}', f'GameDailyHub-v{args.new}'), encoding='utf-8')
            assert f'GameDailyHub-v{args.new}' in client.read_text(encoding='utf-8')
            print('START_VIA_ELEVATED_TASK', flush=True)
            start, attempts = (lambda: run_elevated_task(False)), 2
        else:
            # A second standard UAC prompt is never raised on the user's behalf (a cancelled prompt is their answer).
            print('AWAIT_STANDARD_UAC', flush=True)
            start = lambda: launch_elevated([str(release / 'GameDailyHub.exe'), '--data-dir', str(DATA),
                                             '--port', '17321'], ROOT)
            attempts = 1

        def ready():
            try:
                health = c.get('/api/health').json()
                current = json.loads(marker_path.read_text(encoding='utf-8')) if marker_path.exists() else {}
            except (httpx.HTTPError, ValueError):
                return None
            if health['version'] == args.new and current.get('pid') not in (None, (marker or {}).get('pid')):
                return health
            return None

        start()
        health = wait_ready(ready, start, release, attempts)
        assert health['data_id'] == data_identity(DATA) and health['elevated'] and health['worker_running'], health
        after = saved()
        assert before['profiles'] == after['profiles'] and before['run_count'] == after['run_count']
        for key, value in before['settings'].items():
            if not key.startswith('assist_control_'):
                assert after['settings'][key] == value, key
        assist = {g: c.get(f'/api/native/{g}/equipment-assist').json() for g in ('starrail', 'zzz')}
        assert all(not x['enabled'] for x in assist.values())
    listeners = [x for x in psutil.net_connections(kind='tcp') if x.status == psutil.CONN_LISTEN and x.laddr.port in (17321, 17408)]
    assert len(listeners) == 1 and listeners[0].laddr.ip == '127.0.0.1' and listeners[0].laddr.port == 17321
    result = dict(health=health, backup=str(backup), cold_start=cold, modules_match_source=len(modules), ocr=ocr,
                  assets_frontend_match=True, manifests_verified=True, saved_data_preserved=True, assist_off=True,
                  tasks_submitted=0, production_retained=True)
    (ROOT / f'.tmp/switched-v{args.new}.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
