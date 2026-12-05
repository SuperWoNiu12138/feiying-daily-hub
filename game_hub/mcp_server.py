from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from .service import Hub


def create_mcp(hub: Hub):
    mcp = FastMCP(
        "绯英小助手", stateless_http=True, json_response=True, streamable_http_path="/",
        instructions=("本机游戏日常管理平台。先列出游戏。终末地使用 MaaEnd 当前实例 endfield:current，无需在平台保存；其他游戏提交已保存的 profile_id。"
                      "执行是异步的：保存 run.id，之后查询结果。重复请求应使用相同 request_key。"
                      "成功仅代表所选配置完成，不代表全部游戏日常；unknown/needs_attention 需要人工处理。子项 waiting_user 表示平台已暂停等用户处理，由用户决定后用 resolve_run 回应。"
                      "配置未覆盖的游戏或日常不能声称完成；不要自动修改资源消耗策略或盲目重试失败任务。"),
    )
    read = ToolAnnotations(readOnlyHint=True, destructiveHint=False)

    @mcp.tool(annotations=read)
    def list_games() -> dict:
        """列出游戏、终末地当前 MaaEnd 实例入口、其他游戏的已保存配置和队列状态。"""
        return {"games": hub.games(), "queue_hold": hub.store.setting("queue_hold")}

    @mcp.tool(annotations=read)
    def get_equipment_assist(game: str) -> dict:
        """查询星铁/绝区零装备实时辅助状态，不启动观察或操作游戏。"""
        from .native.equipment_assist import assist_status
        return assist_status(hub.store, game)

    @mcp.tool()
    def set_equipment_assist(game: str, enabled: bool) -> dict:
        """开启/关闭前台结算装备辅助；只按保存规则标记，不刷本/分解/继续挑战。重启默认关闭。"""
        from .native.equipment_assist import set_assist
        return set_assist(hub.store, game, enabled)

    @mcp.tool()
    def open_tool(game: str) -> dict:
        """仅打开工具软件或显示已有窗口，不提交日常任务。game 为 endfield、starrail 或 zzz。"""
        return hub.open_tool(game)

    @mcp.tool()
    def submit_daily(profile_id: str, request_key: str) -> dict:
        """执行日常；终末地传 endfield:current，其他游戏传已启用 profile_id。run 为空且 already_running 表示 MaaEnd 已忙，未重复开始。request_key 重试复用。"""
        if not 1 <= len(request_key) <= 128:
            raise ValueError("request_key 长度应为 1 到 128")
        return hub.submit(profile_id, request_key)

    @mcp.tool(annotations=read)
    def get_run(run_id: str) -> dict:
        """查询任务及各子项进度；终态 unknown 表示结果待确认，不等于成功。"""
        return hub.store.run(run_id)

    @mcp.tool(annotations=read)
    def list_runs(limit: int = 20) -> dict:
        """查询近期任务，包含排队和正在执行的任务。"""
        return {"runs": hub.store.runs(max(1, min(limit, 100)))}

    @mcp.tool()
    def cancel_run(run_id: str) -> dict:
        """请求取消任务。cancelling 表示尚未确认停止，应继续查询。"""
        return hub.store.cancel(run_id)

    @mcp.tool()
    def resolve_run(run_id: str, item_id: str, action: str) -> dict:
        """回应暂停等待人工处理（子项 status=waiting_user，reason 为原因）的任务：continue 重试该项、skip 跳过、stop 停止。
        只在用户已在游戏里处理好并明确要求时调用；不要自行替用户决定。"""
        return hub.store.resolve(run_id, item_id, action)

    @mcp.tool(annotations=read)
    def get_run_logs(run_id: str, after: int = 0) -> dict:
        """读取任务日志，after 为上次返回的最后一个 seq，单次最多 200 条。"""
        return {"events": hub.store.events(run_id, max(0, after))}

    return mcp
