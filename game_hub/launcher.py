"""Lazy desktop bootstrap shared by the STDIO MCP bridge and the desktop app."""
from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path
from urllib.parse import urlparse

import httpx
from filelock import FileLock, Timeout

from .paths import SERVICE_ID, data_identity, default_data_dir, desktop_command
from .elevation import elevated_task_installed, is_admin, launch_elevated, run_elevated_task

DEFAULT_URL = "http://127.0.0.1:17321"


def check_url(base: str):
    url = urlparse(base)
    if (url.scheme != "http" or url.hostname not in ("127.0.0.1", "localhost")
            or url.username or url.password or url.path not in ("", "/") or url.query or url.fragment):
        raise ValueError("客户端启动入口只允许本机 HTTP 地址")
    return url.port or 80


def probe(base: str, directory: Path):
    check_url(base)
    try:
        with httpx.Client(timeout=1, trust_env=False) as client:
            response = client.get(base + "/api/health")
    except (httpx.ConnectError, httpx.ConnectTimeout):
        return None
    except httpx.HTTPError as exc:
        raise ValueError("本机端口没有返回可用的平台状态，请检查已有程序") from exc
    try:
        health = response.json()
    except ValueError as exc:
        raise ValueError("本机端口已被其他程序占用") from exc
    if (response.status_code != 200 or health.get("service_id") != SERVICE_ID
            or health.get("data_id") != data_identity(directory)):
        raise ValueError("本机端口已被其他程序或另一数据目录的平台占用")
    if not health.get("worker_running"):
        raise ValueError("平台已启动，但执行器离线，请退出已有平台后重新启动")
    return health


def request_show(directory: Path):
    (directory / "desktop.show").write_text(str(time.time_ns()), encoding="ascii")


def desktop_is_open(directory: Path):
    try:
        with FileLock(str(directory/'desktop.lock'), timeout=0):
            return False
    except Timeout:
        return True


def ensure_platform(base: str = DEFAULT_URL, directory: Path | None = None, show_window=False):
    directory = (directory or default_data_dir()).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    port = check_url(base)
    with FileLock(str(directory / "launch.lock"), timeout=40):
        health = probe(base, directory)
        if health:
            if health.get('elevated') is False:
                raise ValueError('现有小助手未以管理员模式运行。请先退出它，再重新启动；不会中断已有任务或另建执行器。')
            if show_window:
                request_show(directory)
                # An HTTP-only instance has no client. Start one that attaches
                # to that same server; the desktop lock prevents duplicate UIs.
                if not desktop_is_open(directory):
                    launch_desktop(directory, port, background=False)
            return {"started": False, "url": base, "worker_running": True}
        launch_desktop(directory, port, background=not show_window)
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            time.sleep(0.3)
            health = probe(base, directory)
            if health:
                return {"started": True, "url": base, "worker_running": True}
        raise ValueError("客户端未能在时限内启动，请查看数据目录中的 desktop.log")


def launch_desktop(directory: Path, port: int, background=True):
    command = desktop_command(directory, port, background)
    if os.name == 'nt' and not is_admin():
        # The user-installed elevated task starts the deployed client with default data/port, no prompt.
        if (port == 17321 and directory.resolve() == default_data_dir().resolve()
                and elevated_task_installed(background)):
            run_elevated_task(background)
            return None
        launch_elevated(command, directory)
        return None
    options = {}
    if os.name == "nt":
        options["creationflags"] = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
        # A newly launched application must not inherit a onefile parent's
        # temporary runtime lifetime if the optional bridge is later frozen.
    environment = os.environ.copy()
    environment["PYTHONUTF8"] = "1"
    environment["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    try:
        return subprocess.Popen(command, cwd=directory, env=environment, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **options)
    except OSError as exc:
        raise ValueError("无法启动桌面客户端，请检查 EXE 或桌面依赖是否已安装") from exc
