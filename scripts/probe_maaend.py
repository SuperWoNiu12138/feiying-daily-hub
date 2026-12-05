"""Read-only integration probe. --launch opens MXU without triggering task execution."""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx

from game_hub.adapters import MaaEndAdapter, tool_processes
from game_hub.catalog import Catalog
from game_hub.store import Store


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--launch", action="store_true")
    args = parser.parse_args()
    catalog = Catalog(Store(Path(__file__).resolve().parent.parent / "data"))
    config, _ = catalog.load()
    root = catalog.root
    process = None
    try:
        if args.launch:
            if config.get("settings", {}).get("autoRunOnLaunch", False):
                raise RuntimeError("MaaEnd 启用了启动后自动运行，不能执行无任务探测。请先在工具中关闭该选项。")
            if tool_processes(root):
                raise RuntimeError("MaaEnd 已在运行，本探测不会接管现有进程。")
            startup = subprocess.STARTUPINFO()
            startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startup.wShowWindow = 0
            process = subprocess.Popen([str(root / "MaaEnd.exe")], cwd=root, startupinfo=startup,
                                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        port = config.get("settings", {}).get("webServerPort", 12701) or 12701
        with httpx.Client(timeout=1, trust_env=False) as client:
            deadline = time.monotonic() + (30 if args.launch else 3)
            while time.monotonic() < deadline:
                for candidate in range(port, min(port + 10, 65536)):
                    try:
                        base = f"http://127.0.0.1:{candidate}"
                        response = client.get(base + "/api/interface")
                        response.raise_for_status()
                        identity = response.json()
                        if Path(identity.get("basePath", "")).resolve() != root:
                            continue
                        state = client.get(base + "/api/maa/state")
                        state.raise_for_status()
                        logs = client.get(base + "/api/logs")
                        logs.raise_for_status()
                        print(json.dumps({"endpoint": base, "project": identity.get("interface", {}).get("name"),
                                          "state_keys": list(state.json()), "logs_type": type(logs.json()).__name__,
                                          "tasks_submitted": 0}, ensure_ascii=False))
                        return
                    except (httpx.HTTPError, ValueError):
                        continue
                time.sleep(0.4)
        raise RuntimeError("未探测到可用的 MaaEnd 本机接口。")
    finally:
        if process is not None and not MaaEndAdapter._cleanup(process, root):
            raise RuntimeError("无法关闭本次探测启动的 MaaEnd，请手动检查。")


if __name__ == "__main__":
    main()
