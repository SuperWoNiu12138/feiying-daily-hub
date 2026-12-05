"""Zip a built desktop/GameDailyHub-v<VERSION> into the published layout, with SHA256SUMS and its signature.

Layout inside the zip:  FeiyingDailyHub/client.cmd, client.ico, mcp.cmd, README.txt, versions/GameDailyHub-v<VERSION>/...
Signing key: env FEIYING_SIGNING_KEY (base64 Ed25519 seed); without it the .sig file is skipped (local test).
Usage: python scripts/package-release.py [--out .tmp/release]
"""
import argparse
import base64
import hashlib
import os
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from game_hub.release_layout import ICON, ICON_SOURCE, release_folder, write_launchers  # noqa: E402
from game_hub.version import VERSION  # noqa: E402

TOP = 'FeiyingDailyHub'
README = """绯英小助手 v{version}

1. 双击 client.cmd 启动（首次会弹出 Windows 管理员确认，请点“是”）。
   给 client.cmd 建桌面快捷方式时，图标选同一文件夹里的 client.ico，更新后图标不变。
2. 第一次打开会有使用引导：选择游戏、终末地需要先从 https://maaend.com/ 下载 MaaEnd。
3. 以后的新版本在客户端“设置 → 版本与更新”里一键下载，配置和记录都会保留。

如果 Windows 提示“已保护你的电脑”：点“更多信息”→“仍要运行”。
下载 zip 后先右键 → 属性 → 勾选“解除锁定”再解压，可避免该提示。

使用自动化工具可能违反游戏用户协议，存在账号风险，请自行承担。
完整说明：https://github.com/SuperWoNiu12138/feiying-daily-hub
"""


def sign(data: bytes):
    seed = os.environ.get('FEIYING_SIGNING_KEY', '').strip()
    if not seed:
        return None
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    return base64.b64encode(Ed25519PrivateKey.from_private_bytes(base64.b64decode(seed)).sign(data))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', default=str(ROOT / '.tmp' / 'release'))
    parser.add_argument('--require-signature', action='store_true', help='fail when FEIYING_SIGNING_KEY is missing (CI)')
    args = parser.parse_args()
    built = ROOT / 'desktop' / f'GameDailyHub-v{VERSION}'
    if not (built / 'GameDailyHub.exe').is_file():
        sys.exit(f'Build first: {built} missing')
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    name = f'FeiyingDailyHub-v{VERSION}-win-x64.zip'
    archive = out / name
    with tempfile.TemporaryDirectory() as stage:
        stage = Path(stage)
        (stage / 'versions').mkdir()
        # Launchers are generated against a placeholder exe, then the real tree is zipped.
        (stage / release_folder(VERSION)).mkdir(parents=True)
        (stage / release_folder(VERSION) / 'GameDailyHub.exe').touch()
        write_launchers(stage, VERSION)
        with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            for launcher in ('client.cmd', 'mcp.cmd'):
                zf.write(stage / launcher, f'{TOP}/{launcher}')
            zf.write(built / ICON_SOURCE, f'{TOP}/{ICON}')
            zf.writestr(f'{TOP}/README.txt', README.format(version=VERSION).replace('\n', '\r\n').encode('utf-8-sig'))
            for path in sorted(built.rglob('*')):
                if path.is_file():
                    zf.write(path, f'{TOP}/{release_folder(VERSION).replace(chr(92), "/")}/{path.relative_to(built).as_posix()}')
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    sums = f'{digest}  {name}\n'.encode('ascii')
    (out / 'SHA256SUMS').write_bytes(sums)
    signature = sign(sums)
    if args.require_signature and not signature:
        sys.exit('FEIYING_SIGNING_KEY is required for a published release')
    if signature:
        (out / 'SHA256SUMS.sig').write_bytes(signature + b'\n')
    print(archive, digest, 'signed' if signature else 'UNSIGNED (no FEIYING_SIGNING_KEY)')


if __name__ == '__main__':
    main()
