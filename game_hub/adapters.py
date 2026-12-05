from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path
from typing import Callable, Protocol
from urllib.parse import quote

import httpx
import psutil

from .catalog import Catalog
from .redact import redact
from .store import Store
from .external_process import popen as external_popen


class Adapter(Protocol):
    def execute(self, run: dict, stopping: Callable[[], bool]) -> tuple[str, str]: ...


def tool_processes(root: Path):
    matches = []
    for process in psutil.process_iter(["pid", "exe", "name", "create_time"]):
        try:
            if root is not None and process.info["exe"] and Path(process.info["exe"]).resolve().is_relative_to(root):
                matches.append(process)
            elif not process.info["exe"] and (process.info["name"] or "").lower() == "maaend.exe":
                # A higher-privilege process may hide its executable path. Treat it
                # as busy rather than forwarding autostart arguments into it.
                matches.append(process)
        except (psutil.Error, OSError):
            continue
    return matches


def desktop_ready():
    if os.name != "nt":
        return False, "真实游戏执行仅支持 Windows"
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.OpenInputDesktop.restype = wintypes.HANDLE
    user32.OpenInputDesktop.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    user32.CloseDesktop.argtypes = [wintypes.HANDLE]
    handle = user32.OpenInputDesktop(0, False, 0x0100)
    if not handle:
        return False, "当前没有可访问的交互桌面，请解锁电脑后重试"
    user32.CloseDesktop(handle)
    return True, "交互桌面可访问"


def update_items(items: list[dict], state: dict):
    statuses = state.get("task_run_state", {}).get("statuses", {})
    supported = {"pending", "running", "succeeded", "failed", "idle"}
    return [{**item, "status": (statuses[item["id"]] if statuses.get(item["id"]) in supported else item["status"])}
            for item in items]


def classify_result(items: list[dict], state: dict):
    overall = state.get("task_run_state", {}).get("overall_status")
    if state.get("is_running") or overall in (None, "Running"):
        return None
    if overall == "Failed" or any(item["status"] == "failed" for item in items):
        return "failed", "MaaEnd 报告任务失败，请查看执行记录；未完成项目不会计为成功"
    if overall == "Succeeded":
        if items and all(item["status"] == "succeeded" for item in items):
            return "succeeded", "MaaEnd 已完成所选配置；未配置的游戏日常未验证"
        return "unknown", "工具报告结束，但缺少部分子任务的成功记录，请核对结果"
    return None


class MaaEndAdapter:
    """Use an owned MXU process; never attach to or stop a user's existing process."""

    def __init__(self, store: Store):
        self.store = store

    def execute(self, run, stopping):
        snapshot = run["snapshot"]
        root = Path(snapshot["root"])
        run_id = run["id"]
        profile = self.store.profile(run["profile_id"])
        catalog = Catalog(self.store)
        # Validate again at dispatch, because a job may have waited in the queue.
        current = catalog.validate(profile)
        if current["fingerprint"] != snapshot["fingerprint"] or current["root"] != snapshot["root"]:
            return "needs_attention", "排队期间任务配置发生变化，请重新提交"
        ready, reason = desktop_ready()
        if not ready:
            return "needs_attention", reason
        if tool_processes(root):
            return "needs_attention", "MaaEnd 已在运行。请先关闭它再提交，平台不会接管已有进程。"
        if stopping():
            return "cancelled", "任务在启动前已取消"
        self.store.event(run_id, "启动 MaaEnd 已保存实例：" + snapshot["instance_name"])
        process = None
        try:
            startup = None
            if os.name == "nt":
                startup = subprocess.STARTUPINFO()
                startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                startup.wShowWindow = 0
            # Keep MXU alive after the task so the final state can be observed reliably.
            # No --quit-after-run: a process exit alone is not proof of task success.
            process = external_popen(
                [str(root / "MaaEnd.exe"), "--autostart", "--instance", snapshot["instance_name"]],
                cwd=root, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                startupinfo=startup,
            )
            created = psutil.Process(process.pid).create_time()
            self.store.update(run_id, pid=process.pid, process_created=created, message="MaaEnd 正在启动并连接游戏")
            with httpx.Client(timeout=2, trust_env=False) as client:
                result = self._monitor(client, process, root, run, stopping)
        except OSError as exc:
            result = ("needs_attention", "工具启动失败，请检查路径和运行权限：" + redact(str(exc)))
        finally:
            if process is not None:
                cleaned = self._cleanup(process, root)
                if not cleaned:
                    result = ("unknown", "无法确认平台启动的工具已停止，队列已暂停，请手动检查")
        return result

    @staticmethod
    def _cleanup(process, root):
        if process.poll() is not None:
            return not tool_processes(root)
        try:
            parent = psutil.Process(process.pid)
            # Only terminate descendants belonging to this tool directory, never a game
            # or launcher started by a pre-action outside that directory.
            children = []
            for child in parent.children(recursive=True):
                try:
                    if Path(child.exe()).resolve().is_relative_to(root):
                        children.append(child)
                except (psutil.Error, OSError):
                    continue
            parent.terminate()
            for child in children:
                try:
                    child.terminate()
                except psutil.NoSuchProcess:
                    pass
            _, alive = psutil.wait_procs([parent, *children], timeout=4)
            for child in alive:
                child.kill()
            _, alive = psutil.wait_procs(alive, timeout=3)
            process.wait(timeout=2)
            return not alive and not tool_processes(root)
        except psutil.NoSuchProcess:
            return not tool_processes(root)
        except (psutil.Error, OSError, subprocess.TimeoutExpired):
            return False

    def _monitor(self, client, process, root, run, stopping):
        run_id = run["id"]
        snapshot = run["snapshot"]
        instance_id = snapshot["instance_id"]
        start = time.monotonic()
        endpoint = None
        seen_logs = set()
        items = run["items"]
        observed = False
        last_seen = start
        stop_started = None
        stop_reason = None
        while True:
            elapsed = time.monotonic() - start
            timed_out = elapsed >= snapshot["timeout_seconds"]
            should_stop = stopping() or timed_out
            if should_stop and stop_started is None:
                stop_started = time.monotonic()
                stop_reason = "failed" if timed_out else "cancelled"
                self.store.event(run_id, "执行超时，正在停止" if timed_out else "收到取消请求，正在停止")
            if process.poll() is not None:
                return (stop_reason or "unknown", "工具已停止" if stop_reason else "MaaEnd 意外退出，未获得完整结果，请核对")
            if endpoint is None:
                for port in range(int(snapshot["port"]), min(int(snapshot["port"]) + 10, 65536)):
                    try:
                        url = f"http://127.0.0.1:{port}"
                        response = client.get(url + "/api/interface")
                        response.raise_for_status()
                        identity = response.json()
                        if (identity.get("interface", {}).get("name") == "MaaEnd"
                                and Path(identity.get("basePath", "")).resolve() == root):
                            endpoint = url
                            break
                    except (httpx.HTTPError, ValueError, TypeError):
                        continue
            if endpoint:
                try:
                    response = client.get(endpoint + "/api/maa/state")
                    response.raise_for_status()
                    state = response.json().get("instances", {}).get(instance_id)
                    if state:
                        last_seen = time.monotonic()
                        run_state = state.get("task_run_state", {})
                        if state.get("is_running") or run_state.get("overall_status"):
                            observed = True
                        latest = update_items(items, state)
                        if latest != items:
                            items = latest
                            self.store.update(run_id, items=items, message="正在执行：" + ", ".join(
                                item["label"] for item in items if item["status"] == "running"))
                        if stop_started:
                            if not state.get("is_running") and (observed or elapsed > 3):
                                return stop_reason, "任务已停止" if stop_reason == "cancelled" else "任务执行超时，已停止"
                            # Stop is idempotent and retried until acknowledged or cleanup deadline.
                            client.post(endpoint + f"/api/maa/instances/{quote(instance_id, safe='')}/tasks/stop")
                        elif observed:
                            result = classify_result(items, state)
                            if result:
                                return result
                    self._logs(client, endpoint, instance_id, run_id, seen_logs)
                except (httpx.HTTPError, ValueError, TypeError, AttributeError):
                    pass
            if stop_started and time.monotonic() - stop_started > 10:
                return stop_reason, "已结束平台启动的工具进程" if stop_reason == "cancelled" else "执行超时，已结束工具进程"
            if not observed and elapsed > 90:
                return "needs_attention", "MaaEnd 未开始执行。请检查游戏登录、窗口、权限及工具配置。"
            if observed and time.monotonic() - last_seen > 30:
                return "unknown", "与 MaaEnd 的状态连接中断，无法确认结果，已停止本次工具进程"
            time.sleep(0.4)

    def _logs(self, client, endpoint, instance_id, run_id, seen):
        response = client.get(endpoint + "/api/logs")
        response.raise_for_status()
        for entry in response.json().get(instance_id, []):
            key = entry.get("id") or (entry.get("timestamp"), entry.get("message"))
            if key not in seen:
                seen.add(key)
                self.store.event(run_id, redact(str(entry.get("message", ""))), str(entry.get("type", "info")))
