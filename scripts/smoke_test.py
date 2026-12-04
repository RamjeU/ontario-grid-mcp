"""Live check against the real IESO site: start the server over stdio, call every tool, print the results.

    python scripts/smoke_test.py
"""

import asyncio
import json
import sys
from datetime import timedelta

from mcp import Client, StdioServerParameters

from ontario_grid_mcp.market_time import now_market


async def main() -> None:
    today = now_market().date()
    two_days_ago = (today - timedelta(days=2)).isoformat()
    calls = [
        ("get_current_grid_status", {}),
        ("get_hourly_demand", {"date": two_days_ago}),
        ("get_generation_mix", {"date": two_days_ago}),
        ("find_demand_peaks", {"start_date": f"{today.year}-01-01", "end_date": two_days_ago, "top_n": 3}),
    ]
    params = StdioServerParameters(command=sys.executable, args=["-m", "ontario_grid_mcp.server"])
    async with Client(params) as client:
        print("tools:", [t.name for t in (await client.list_tools()).tools])
        for name, args in calls:
            r = await client.call_tool(name, args)
            body = r.structured_content if r.structured_content is not None else r.content[0].text
            if name == "get_hourly_demand" and isinstance(body, dict):
                body = body["summary"]
            print(f"\n== {name} {args} {'ERROR' if r.is_error else ''}\n{json.dumps(body, indent=2)}")


if __name__ == "__main__":
    asyncio.run(main())
