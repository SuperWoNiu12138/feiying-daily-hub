"""STDIO MCP entry: lazily starts the desktop, and never owns its own queue."""
import os
import sys
from urllib.parse import urlparse

import httpx
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from .launcher import ensure_platform
from .paths import default_data_dir


def main():
    base = os.environ.get("GAME_HUB_URL", "http://127.0.0.1:17321").rstrip("/")
    parsed = urlparse(base)
    if parsed.scheme != "http" or parsed.hostname not in ("127.0.0.1", "localhost", "::1"):
        raise ValueError("STDIO 桥接只允许连接本机平台")
    mcp = FastMCP("绯英小助手", instructions=(
        "绯英小助手：本机游戏日常平台。start_platform 可启动并显示桌面客户端；其他工具会在服务未启动时自动后台唤起客户端。"
        "先 list_games；终末地 profile_id=endfield:current 使用 MaaEnd 当前实例，无需另存。其他游戏使用已保存且启用的配置。submit_daily 返回 run 时保存 run.id 并通过 get_run 查询；already_running 且 run 为空表示 MaaEnd 手动任务正在执行，未重复开始。"
        "成功仅代表所选配置完成，不代表全部游戏日常。重复请求复用 request_key。"
        "终末地未选择实例时引导用户在 MaaEnd 中选择，不在平台重配。其他游戏未保存配置时引导用户在客户端核对保存；不要猜测配置或修改资源消耗。"))

    def call(method, route, **kwargs):
        ensure_platform(base)
        try:
            with httpx.Client(base_url=base, timeout=10, trust_env=False) as client:
                response = client.request(method, route, **kwargs)
                if response.is_error:
                    raise ValueError(response.json().get("detail", "平台请求失败"))
                return response.json()
        except httpx.HTTPError as exc:
            raise ValueError("无法连接本机平台，请检查客户端的数据目录日志") from exc

    read = ToolAnnotations(readOnlyHint=True)

    @mcp.tool()
    def start_platform(show_window: bool = True) -> dict:
        """启动本机管理客户端及服务；已在运行时复用。show_window=False 时只在托盘后台运行。"""
        return ensure_platform(base, default_data_dir(), show_window=show_window)

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False))
    def list_games() -> dict:
        """列出游戏、已保存配置和队列状态；平台未运行时会自动启动客户端到托盘。"""
        overview = call("GET", "/api/overview")
        return {"games": overview["games"], "queue_hold": overview["queue_hold"]}

    @mcp.tool()
    def open_tool(game: str) -> dict:
        """仅打开指定游戏的工具软件，不执行日常。game 为 endfield、starrail 或 zzz。"""
        if game not in ("endfield", "starrail", "zzz"):
            raise ValueError("不支持的游戏")
        ensure_platform(base, default_data_dir(), show_window=True)
        return call("POST", f"/api/tools/{game}/open")

    @mcp.tool()
    def submit_daily(profile_id: str, request_key: str) -> dict:
        return call("POST", "/api/runs", json={"profile_id": profile_id, "request_key": request_key})

    @mcp.tool(annotations=read)
    def get_equipment_assist(game: str) -> dict:
        """查询星铁/绝区零装备实时辅助，不开启观察。"""
        if game not in ('starrail', 'zzz'):
            raise ValueError('装备实时辅助仅支持星铁和绝区零')
        return call('GET', f'/api/native/{game}/equipment-assist')

    @mcp.tool()
    def set_equipment_assist(game: str, enabled: bool) -> dict:
        """开启/关闭按保存规则自动筛选前台刷本结算；不战斗、不分解、不继续挑战。"""
        if game not in ('starrail', 'zzz'):
            raise ValueError('装备实时辅助仅支持星铁和绝区零')
        return call('PUT', f'/api/native/{game}/equipment-assist', json={'enabled': enabled})

    @mcp.tool(annotations=read)
    def get_run(run_id: str) -> dict:
        return call("GET", "/api/runs/" + quote_id(run_id))

    @mcp.tool(annotations=read)
    def list_runs(limit: int = 20) -> dict:
        return {"runs": call("GET", "/api/runs", params={"limit": max(1, min(limit, 100))})}

    @mcp.tool()
    def cancel_run(run_id: str) -> dict:
        return call("POST", "/api/runs/" + quote_id(run_id) + "/cancel")

    @mcp.tool(annotations=read)
    def get_run_logs(run_id: str, after: int = 0) -> dict:
        return {"events": call("GET", "/api/runs/" + quote_id(run_id) + "/logs", params={"after": max(0, after)})}

    try:
        mcp.run(transport="stdio")
    finally:
        # The SDK's UTF-8 wrapper may close stdout's buffer on EOF. A frozen
        # bootloader flushes the stream explicitly while shutting down.
        if getattr(sys, "frozen", False):
            sys.stdout = sys.__stdout__ = open(os.devnull, "w", encoding="utf-8")
            if sys.stderr is not None and sys.stderr.closed:
                sys.stderr = sys.__stderr__ = open(os.devnull, "w", encoding="utf-8")


def quote_id(value):
    if not value or not all(char in "0123456789abcdef" for char in value):
        raise ValueError("任务编号格式错误")
    return value


if __name__ == "__main__":
    main()
