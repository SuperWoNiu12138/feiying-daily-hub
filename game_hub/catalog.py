from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path

import pyjson5

from .store import Conflict, Store
from .external_process import popen as external_popen

DEFAULT_MAAEND = ""  # Each user chooses their MaaEnd folder; nothing machine-specific is assumed.
GAMES = [
    {"id": "endfield", "name": "明日方舟：终末地", "short": "终末地", "adapter": "MaaEnd", "available": True},
    {"id": "starrail", "name": "崩坏：星穹铁道", "short": "崩铁", "adapter": "自研任务执行器", "available": True},
    {"id": "zzz", "name": "绝区零", "short": "绝区零", "adapter": "自研任务执行器", "available": True},
]


def read_json(path: Path):
    if path.stat().st_size > 16 * 1024 * 1024:
        raise ValueError("配置文件过大")
    content = path.read_text(encoding="utf-8-sig")
    try:
        return json.loads(content)
    except json.JSONDecodeError:
        try:
            return pyjson5.decode(content)
        except pyjson5.Json5Exception as exc:
            raise ValueError(f"无法解析工具声明文件：{path.name}") from exc


class Catalog:
    def __init__(self, store: Store):
        self.store = store

    @property
    def root(self):
        """None until the user chooses a folder: Path("") would resolve to the working directory, and every
        process there, the platform itself included, would then count as a running MaaEnd."""
        chosen = self.store.setting("maaend_path", DEFAULT_MAAEND)
        return Path(chosen).resolve() if chosen else None

    def load(self):
        if not self.store.setting("maaend_path", DEFAULT_MAAEND):
            raise ValueError("尚未选择 MaaEnd 目录，请先从 maaend.com 下载 MaaEnd，再在终末地页面选择它的文件夹")
        root = self.root
        if not (root / "MaaEnd.exe").is_file():
            raise ValueError("未找到 MaaEnd.exe，请在设置中填写工具目录")
        config = read_json(root / "config" / "mxu-MaaEnd.json")
        interface = read_json(root / "interface.json")
        if interface.get("name") != "MaaEnd":
            raise ValueError("工具目录不是 MaaEnd 项目")
        return config, interface

    def labels(self, interface):
        root = self.root
        translation = read_json(root / "locales" / "interface" / "zh_cn.json")
        labels = {}
        for file in interface.get("import", []):
            path = (root / file).resolve()
            if not path.is_relative_to(root) or not path.is_file():
                continue
            for task in read_json(path).get("task", []):
                label = task.get("label", task["name"])
                labels[task["name"]] = translation.get(label.removeprefix("$"), label) if label.startswith("$") else label
        return labels

    def options(self, interface):
        """Every option name MaaEnd declares (interface.json and its imports), or None when a file cannot be
        read or declares none, so a missing file never makes a saved choice look retired (maa_update)."""
        root = self.root
        names = set(interface.get("option") or {})
        try:
            for file in interface.get("import", []):
                path = (root / file).resolve()
                if not path.is_relative_to(root) or not path.is_file():
                    return None
                names |= set(read_json(path).get("option") or {})
        except (OSError, ValueError, AttributeError):
            return None
        return names or None

    def instances(self):
        config, interface = self.load()
        labels = self.labels(interface)
        result = []
        for instance in config.get("instances", []):
            controller = instance.get("controllerName", "")
            tasks = []
            for task in instance.get("tasks", []):
                enabled = task.get("enabled", True)
                per_controller = task.get("enabledByController")
                if isinstance(per_controller, dict):
                    enabled = per_controller.get(controller, enabled)
                if enabled:
                    name = task.get("taskName", "")
                    tasks.append({"id": task["id"], "name": name, "label": labels.get(name, name)})
            result.append({"id": instance["id"], "name": instance.get("name", instance["id"]),
                           "controller": controller, "tasks": tasks, "supported": controller == "Win32-Front"})
        return result

    @staticmethod
    def choices(instance_id, config):
        """The parts of MaaEnd's config a fingerprint covers besides its install path and version."""
        instance = next((item for item in config.get("instances", []) if item["id"] == instance_id), None)
        if instance is None:
            raise ValueError("MaaEnd 中已找不到该实例，请重新保存配置")
        return {"instance": instance, "global": config.get("globalOptionValues"), "settings": {
            key: config.get("settings", {}).get(key) for key in
            ("preActionConnectDelaySec", "tcpCompatMode", "webServerEnabled", "webServerPort")}}

    def fingerprint(self, instance_id, config=None, interface=None, *, options_only=False):
        """options_only leaves out MaaEnd's own version and resources: what the user chose, which an update
        MaaEnd installs by itself must not change before the platform presses Start (maa_update)."""
        if config is None or interface is None:
            config, interface = self.load()
        # Include all behavior-affecting instance fields, resource version, path and globals.
        # The digest is stored; credentials and detailed options are never copied into hub responses.
        payload = {"root": str(self.root), **self.choices(instance_id, config)}
        if not options_only:
            payload.update(version=interface.get("version"), resource=interface.get("resource"))
        return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()).hexdigest()

    def current(self):
        config, _ = self.load()
        instance = next((i for i in self.instances() if i['id'] == config.get('lastActiveInstanceId')), None)
        if not instance or not instance['supported'] or not instance['tasks']:
            raise ValueError('请在 MaaEnd 中选中一个已勾选任务的 PC 前台实例，平台会直接使用该实例，无需另外保存')
        return instance

    def save(self, instance_id, timeout, enabled):
        instance = next((item for item in self.instances() if item["id"] == instance_id), None)
        if not instance or not instance["supported"]:
            raise ValueError("请选择 MaaEnd 的 Windows PC 前台实例")
        if not instance["tasks"]:
            raise ValueError("该实例未启用任何任务")
        return self.store.save_profile(instance, self.fingerprint(instance_id), timeout, enabled)

    def validate(self, profile):
        if not profile["enabled"]:
            raise ValueError("该配置已停用")
        if self.fingerprint(profile["instance_id"]) != profile["fingerprint"]:
            raise Conflict("MaaEnd 配置或资源版本已变化，请检查后重新保存此配置")
        config, _ = self.load()
        if config.get("settings", {}).get("webServerEnabled") is False:
            raise ValueError("请先在 MaaEnd 中启用本机 Web 服务，以便查询进度和正常停止")
        return {"root": str(self.root), "instance_id": profile["instance_id"],
                "instance_name": profile["name"], "fingerprint": profile["fingerprint"],
                "options_fingerprint": self.fingerprint(profile["instance_id"], options_only=True),
                "timeout_seconds": profile["timeout_seconds"],
                "port": config.get("settings", {}).get("webServerPort", 12701) or 12701,
                "launcher_path": self.store.setting('endfield_launcher_path', '')}

    def inspect(self):
        try:
            config, interface = self.load()
            return {"available": True, "path": str(self.root), "version": interface.get("version"),
                    "instances": self.instances(), "current_instance_id": config.get('lastActiveInstanceId'),
                    "web_enabled": config.get("settings", {}).get("webServerEnabled", True),
                    "launcher_path": self.store.setting('endfield_launcher_path', ''),
                    "message": "通过官方启动器打开终末地后，启动 MaaEnd 当前实例"}
        except (OSError, ValueError, KeyError, TypeError) as exc:
            chosen = self.store.setting("maaend_path", DEFAULT_MAAEND)
            return {"available": False, "path": str(self.root) if chosen else "", "version": None, "instances": [],
                    "message": str(exc)}

    def open_gui(self):
        from .adapters import tool_processes
        from .tool_windows import show_existing, restore_elevated
        config, _ = self.load()
        processes = tool_processes(self.root)
        if processes:
            try:
                shown = show_existing(processes)
            except PermissionError:
                shown = restore_elevated(self.root)
            if not shown:
                raise ValueError("MaaEnd 已在运行，但未能显示主窗口。请尝试从系统托盘打开 MaaEnd；若软件以管理员身份运行，请让小助手使用相同权限。未重复启动，也未提交任务。")
            return {"reused": True, "message": "已显示 MaaEnd 窗口，未提交任务"}
        if config.get("settings", {}).get("autoRunOnLaunch", False):
            raise ValueError("MaaEnd 开启了启动后自动运行。请先在 MaaEnd 设置中关闭该选项，再使用仅打开软件；平台不会修改原配置。")
        logs = self.store.directory / "tool-logs"
        logs.mkdir(exist_ok=True)
        with (logs / "endfield-gui.log").open("ab") as log:
            proc = external_popen([str(self.root / "MaaEnd.exe")], cwd=self.root,
                                    stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                    env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"},
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return {"pid": proc.pid, "reused": False, "message": "已请求启动 MaaEnd，正在初始化界面；未提交日常任务"}
