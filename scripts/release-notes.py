"""Print the GitHub release notes: the CHANGELOG.md section of the current version where that file exists (the private
working copy), otherwise the version alone (the public repository holds source only, user 2026-12-05)."""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from game_hub.version import VERSION  # noqa: E402

changelog = ROOT / 'CHANGELOG.md'
sys.stdout.reconfigure(encoding='utf-8')
if changelog.is_file():
    text = changelog.read_text(encoding='utf-8')
    match = re.search(rf'^## v{re.escape(VERSION)}\s*$(.*?)(?=^## v|\Z)', text, re.M | re.S)
    if not match:
        sys.exit(f'CHANGELOG.md has no "## v{VERSION}" section')
    print(match.group(1).strip())
else:
    print(f'绯英小助手 v{VERSION}')
print('\n---\n下载 `FeiyingDailyHub-v' + VERSION + '-win-x64.zip`，右键 → 属性 → 勾选“解除锁定”后解压，双击 `client.cmd`。'
      '\n已安装的用户可在客户端“设置与记录 → 版本与更新”里一键更新（连不上或太慢会自动改用镜像）。'
      '\n\n打不开 GitHub 或下载很慢时可用镜像下载：'
      f'\n- https://ghfast.top/https://github.com/SuperWoNiu12138/feiying-daily-hub/releases/download/v{VERSION}/FeiyingDailyHub-v{VERSION}-win-x64.zip'
      f'\n- https://gh-proxy.com/https://github.com/SuperWoNiu12138/feiying-daily-hub/releases/download/v{VERSION}/FeiyingDailyHub-v{VERSION}-win-x64.zip')
