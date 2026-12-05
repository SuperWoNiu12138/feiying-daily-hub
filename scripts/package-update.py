"""Turn a release zip into one file that updates an existing install when run: FeiyingDailyHub-update-v<VERSION>.cmd.

The .cmd is a short batch stub, then scripts/update-package.ps1 as UTF-8 text, then the release zip as is. The stub
never reads past its own lines (no labels, so cmd.exe does not scan the binary part); PowerShell reads the script by
offset and the zip as the file's last <size> bytes. The SHA-256 only catches a damaged copy: this file is not signed.
Usage: python scripts/package-update.py [--out .tmp/release-<VERSION>]  (build desktop/GameDailyHub-v<VERSION> first)
"""
import argparse
import hashlib
import subprocess
import zipfile
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from game_hub.version import VERSION  # noqa: E402

# PowerShell 7 started from its own console passes PSModulePath on; Windows PowerShell then cannot load its own
# modules (Get-FileHash "not recognized": CI on 2026-12-05, or a user starting the file from a PowerShell 7 terminal).
STUB = '''@echo off\r
set "FEIYING_UPDATE_SELF=%~f0"\r
set "PSModulePath="\r
powershell -NoProfile -ExecutionPolicy Bypass -Command "$s=[IO.File]::OpenRead($env:FEIYING_UPDATE_SELF);$b=New-Object byte[] {end:08d};[void]$s.Read($b,0,{end:08d});$s.Close();Invoke-Expression ([Text.Encoding]::UTF8.GetString($b,{start:08d},{length:08d}))"\r
exit /b %errorlevel%\r
'''


def stub_for(script_length):
    start = len(STUB.format(end=0, start=0, length=0).encode('ascii'))
    return STUB.format(end=start + script_length, start=start, length=script_length).encode('ascii')


def build(release_zip: Path, version: str, out: Path):
    digest = hashlib.sha256()
    with release_zip.open('rb') as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b''):
            digest.update(chunk)
    size = release_zip.stat().st_size
    script = (ROOT / 'scripts' / 'update-package.ps1').read_text(encoding='utf-8')
    for name, value in (('VERSION', version), ('SIZE', str(size)), ('SHA256', digest.hexdigest())):
        script = script.replace(f'@@{name}@@', value)
    script = script.encode('utf-8')
    target = out / f'FeiyingDailyHub-update-v{version}.cmd'
    with target.open('wb') as sink:
        sink.write(stub_for(len(script)))
        sink.write(script)
        with release_zip.open('rb') as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b''):
                sink.write(chunk)
    return target


def lite_zip(release_zip: Path, version: str, bases, target: Path, min_shared=1 << 20):
    """Only the files that differ from any of the base release zips, plus manifest.txt (every file's SHA-256)
    for the installer to check the result against. Two files sharing a long ending ship once: the second
    carries only its own beginning and a `join` line."""
    prefix = f'FeiyingDailyHub/versions/GameDailyHub-v{version}/'
    with zipfile.ZipFile(release_zip) as release:
        files = {info.filename[len(prefix):]: info for info in release.infolist()
                 if info.filename.startswith(prefix) and not info.is_dir()}
        changed = set()
        for base in bases:
            with zipfile.ZipFile(base) as old:
                old_files = {}
                for info in old.infolist():
                    parts = info.filename.split('/', 3)
                    if len(parts) == 4 and parts[1] == 'versions' and not info.is_dir():
                        old_files[parts[3]] = (info.CRC, info.file_size)
            changed |= {name for name, info in files.items() if old_files.get(name) != (info.CRC, info.file_size)}
        data = {name: release.read(files[name]) for name in changed}
        manifest = [f'file\t{hashlib.sha256(release.read(info)).hexdigest()}\t{info.file_size}\t{name}'
                    for name, info in sorted(files.items())]
        joins, sources = {}, set()
        for name in sorted(changed):
            if name in sources:
                continue
            # A source ships whole, so the installer can append from it before checking anything.
            for source in sorted(changed - {name} - set(joins)):
                shared = 0
                a, b = data[name], data[source]
                while shared < min(len(a), len(b)) and a[-1 - shared] == b[-1 - shared]:
                    shared += 1
                if shared >= min_shared:
                    joins[name] = (source, shared)
                    sources.add(source)
                    break
        with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as lite:
            for launcher in ('client.cmd', 'mcp.cmd'):
                lite.writestr(f'FeiyingDailyHub/{launcher}', release.read(f'FeiyingDailyHub/{launcher}'))
            if 'FeiyingDailyHub/client.ico' in release.namelist():
                lite.writestr('FeiyingDailyHub/client.ico', release.read('FeiyingDailyHub/client.ico'))
            for name in sorted(changed):
                body = data[name][:-joins[name][1]] if name in joins else data[name]
                lite.writestr(prefix + name, body)
            lite.writestr('FeiyingDailyHub/manifest.txt', '\n'.join(
                [f'join\t{name}\t{source}\t{shared}' for name, (source, shared) in sorted(joins.items())] + manifest) + '\n')
    return sorted(changed)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', default=str(ROOT / '.tmp' / f'release-{VERSION}'))
    parser.add_argument('--lite-from', nargs='+', type=Path, metavar='RELEASE_ZIP',
                        help='make a small package with only the files that differ from these releases')
    args = parser.parse_args()
    out = Path(args.out)
    subprocess.run([sys.executable, str(ROOT / 'scripts' / 'package-release.py'), '--out', str(out)], check=True)
    release = out / f'FeiyingDailyHub-v{VERSION}-win-x64.zip'
    if args.lite_from:
        payload = out / f'FeiyingDailyHub-v{VERSION}-lite.zip'
        print('changed', lite_zip(release, VERSION, args.lite_from, payload))
        target = build(payload, VERSION, out)
        target = target.replace(target.with_name(f'FeiyingDailyHub-update-v{VERSION}-lite.cmd'))
    else:
        target = build(release, VERSION, out)
    print(target, target.stat().st_size, hashlib.sha256(target.read_bytes()).hexdigest())


if __name__ == '__main__':
    main()
