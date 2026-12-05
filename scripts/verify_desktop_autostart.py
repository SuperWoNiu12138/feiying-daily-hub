"""Run packaged MCP with no platform, verify lazy startup, then exit that test client."""
import asyncio
import json
import os
import time
from pathlib import Path

import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from game_hub.version import VERSION
ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / ".tmp" / "desktop-autostart"
PORT = 17323


async def main():
    DATA.mkdir(parents=True, exist_ok=True)
    base = f"http://127.0.0.1:{PORT}"
    with httpx.Client(trust_env=False, timeout=1) as client:
        try:
            client.get(base + "/api/health")
        except (httpx.ConnectError, httpx.ConnectTimeout):
            pass
        else:
            raise RuntimeError("Test port already in use; refusing to reuse or stop it")
    parameters = StdioServerParameters(
        command=str(ROOT / "desktop" / f"GameDailyHub-v{VERSION}" / "GameDailyHubMCP.exe"), args=["--mcp"],
        env={**os.environ, "GAME_HUB_DATA": str(DATA), "GAME_HUB_URL": base, "PYTHONUTF8": "1"},
    )
    result = {}
    try:
        async with stdio_client(parameters) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = await session.list_tools()
                assert "start_platform" in [tool.name for tool in tools.tools]
                # This read request must bootstrap a real packaged desktop client.
                listed = await session.call_tool("list_games", {})
                assert not listed.isError, listed.content
                deadline = time.monotonic() + 30
                ready = DATA / "desktop.json"
                while time.monotonic() < deadline and not ready.exists():
                    await asyncio.sleep(0.3)
                assert ready.exists(), "Native WebView did not finish loading"
                show = await session.call_tool("start_platform", {"show_window": False})
                assert not show.isError
                with httpx.Client(trust_env=False, timeout=2) as client:
                    health = client.get(base + "/api/health").json()
                    overview = client.get(base + "/api/overview").json()
                assert health["worker_running"]
                assert not overview["runs"], "This probe must never submit game tasks"
                result = {"ok": True, "tools": len(tools.tools), "lazy_start": True, "native_window_ready": True,
                          "worker_running": True, "tasks_submitted": 0}
    finally:
        (DATA / "desktop.quit").write_text(str(time.time_ns()), encoding="ascii")
        deadline = time.monotonic() + 50
        while time.monotonic() < deadline:
            with httpx.Client(trust_env=False, timeout=1) as client:
                try:
                    client.get(base + "/api/health")
                except (httpx.ConnectError, httpx.ConnectTimeout):
                    result["service_stopped_after_exit"] = True
                    break
            await asyncio.sleep(0.3)
        (DATA / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    assert result.get("service_stopped_after_exit"), result
    print(json.dumps(result))


if __name__ == "__main__":
    asyncio.run(main())
