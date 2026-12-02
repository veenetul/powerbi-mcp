"""List every tool the powerbi-mcp server exposes (stdio, in-process)."""

import asyncio

from fastmcp import Client

from powerbi_mcp import mcp


async def main() -> None:
    async with Client(mcp) as client:
        tools = await client.list_tools()
        print(f"{len(tools)} tools:\n")
        for t in sorted(tools, key=lambda x: x.name):
            desc = (t.description or "").strip().splitlines()[0]
            print(f"  {t.name:22s} {desc}")


if __name__ == "__main__":
    asyncio.run(main())
