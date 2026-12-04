"""End-to-end: a real MCP client talks to the server in-process, with saved IESO files."""

from mcp import Client


async def call(server, name, args=None):
    async with Client(server) as client:
        return await client.call_tool(name, args or {})


async def test_lists_tools_resource_and_prompt(mcp_server):
    async with Client(mcp_server) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
        assert set(tools) == {"get_current_grid_status", "get_hourly_demand", "get_generation_mix", "find_demand_peaks"}
        assert all(t.annotations.read_only_hint for t in tools.values())
        resources = (await client.list_resources()).resources
        assert [str(r.uri) for r in resources] == ["ieso://methodology"]
        prompts = (await client.list_prompts()).prompts
        assert [p.name for p in prompts] == ["daily_grid_briefing"]


async def test_current_status_uses_latest_interval_with_both_values(mcp_server):
    r = await call(mcp_server, "get_current_grid_status")
    assert not r.is_error
    s = r.structured_content
    assert s["as_of"].startswith("2026-12-03 19:15 EST (HE20, interval 4)")
    assert s["ontario_zonal_price_per_mwh"] == 43.88
    assert s["intervals_published_this_hour"] == 4


async def test_hourly_demand(mcp_server):
    r = await call(mcp_server, "get_hourly_demand", {"date": "2026-12-01"})
    s = r.structured_content
    assert len(s["hours"]) == 24
    assert s["summary"]["is_partial_day"] is False
    assert s["summary"]["peak_mw"] == max(h["ontario_demand_mw"] for h in s["hours"])


async def test_generation_mix_for_one_hour(mcp_server):
    r = await call(mcp_server, "get_generation_mix", {"date": "2026-12-02", "hour_ending": 18})
    s = r.structured_content
    assert s["hours_covered"] == 1
    assert 0 < s["clean_share_pct"] <= 100
    assert "estimate" in s["note"]


async def test_generation_mix_explains_missing_day(mcp_server):
    r = await call(mcp_server, "get_generation_mix", {"date": "2026-11-15"})
    assert r.is_error
    assert "latest day available is 2026-12-02" in r.content[0].text


async def test_bad_inputs_are_rejected_clearly(mcp_server, fetcher):
    for name, args in [
        ("get_hourly_demand", {"date": "yesterday"}),
        ("get_hourly_demand", {"date": "2099-01-01"}),
        ("get_generation_mix", {"date": "2026-12-01", "hour_ending": 25}),
        ("find_demand_peaks", {"start_date": "2024-01-01", "end_date": "2026-12-01"}),
    ]:
        r = await call(mcp_server, name, args)
        assert r.is_error, (name, args)
    assert fetcher.calls == []  # nothing was fetched for invalid input


async def test_find_demand_peaks(mcp_server):
    r = await call(mcp_server, "find_demand_peaks", {"start_date": "2026-12-01", "end_date": "2026-12-02", "top_n": 3})
    s = r.structured_content
    assert s["days_with_data"] == 2
    assert len(s["peaks"]) == 2
    assert s["peaks"][0]["ontario_demand_mw"] >= s["peaks"][1]["ontario_demand_mw"]


async def test_methodology_resource(mcp_server):
    async with Client(mcp_server) as client:
        res = await client.read_resource("ieso://methodology")
        assert "hour ending" in res.contents[0].text
