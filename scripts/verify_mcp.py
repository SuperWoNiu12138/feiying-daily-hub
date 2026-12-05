"""Protocol smoke checks against a running hub; only calls read-only tools."""
import argparse
import asyncio
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamablehttp_client

ROOT = Path(__file__).resolve().parent.parent


async def verify_streams(read, write, transport):
    async with ClientSession(read, write) as session:
        await session.initialize()
        tools = await session.list_tools()
        result = await session.call_tool("list_games", {})
        if result.isError:
            raise RuntimeError(result.content)
        print(f"{transport}: initialized, {len(tools.tools)} tools, list_games OK")


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--stdio", action="store_true")
    args = parser.parse_args()
    if args.stdio:
        parameters = StdioServerParameters(command=sys.executable, args=["-m", "game_hub.bridge"], cwd=str(ROOT))
        async with stdio_client(parameters) as (read, write):
            await verify_streams(read, write, "STDIO")
    else:
        async with streamablehttp_client("http://127.0.0.1:17321/mcp/") as (read, write, _):
            await verify_streams(read, write, "HTTP")


if __name__ == "__main__":
    asyncio.run(main())
