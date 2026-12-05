"""Call one platform MCP tool through the deployed STDIO launcher, exactly as chat clients do.

Usage: .venv/Scripts/python.exe scripts/mcp_call.py <tool> ['{"json": "args"}']
"""
import asyncio, json, sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parent.parent


def launcher():
    config = json.loads((ROOT / '.mcp.json').read_text(encoding='utf-8'))['mcpServers']['game_daily_hub']
    return StdioServerParameters(command=config['command'], args=config['args'], cwd=str(ROOT))


async def main():
    tool = sys.argv[1]
    arguments = json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}
    async with stdio_client(launcher()) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.call_tool(tool, arguments)
            for part in result.content:
                print(getattr(part, 'text', part))
            if result.isError:
                sys.exit(1)


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    asyncio.run(main())
