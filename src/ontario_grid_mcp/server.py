"""Ontario Grid MCP server.

Gives an AI assistant read-only tools for Ontario's electricity system, built on the
IESO's public market reports: live demand and price, hourly demand, the generation mix
with an estimated carbon intensity, and peak-demand search.
"""

from __future__ import annotations

import logging
from datetime import date
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from . import analytics, ieso, market_time
from .parsers import parse_demand_csv, parse_gen_output_by_fuel, parse_realtime_totals, parse_zonal_price

EARLIEST = date(2003, 1, 1)
MAX_RANGE_DAYS = 366

INSTRUCTIONS = """\
Tools for Ontario's electricity grid, using the IESO's public reports (reports-public.ieso.ca).
All times are IESO market time: Eastern Standard Time all year, labelled 'hour ending' 1-24
(HE1 = 00:00-01:00 EST). Real-time data is preliminary and can be revised. The generation-by-fuel
report is published once a day for the previous day, so 'today' is usually not available yet.
Carbon intensity is an estimate from IPCC median life-cycle factors, not a measured value.
Report numbers as the tools return them, including any warnings or partial-data notes."""

READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=True, idempotent_hint=True)


def _parse_date(value: str, field: str = "date") -> date:
    try:
        d = date.fromisoformat(value.strip())
    except (AttributeError, ValueError):
        raise ToolError(f"{field} must be an ISO date like 2026-12-01, got {value!r}.") from None
    today = market_time.now_market().date()
    if d < EARLIEST or d > today:
        raise ToolError(f"{field} must be between {EARLIEST} and today ({today}) in market time.")
    return d


def create_server(fetch: ieso.Fetcher | None = None) -> MCPServer:
    """Build the server. Tests pass a fake ``fetch`` that serves saved IESO files."""
    fetch = fetch or ieso.IesoClient()
    mcp = MCPServer(
        "ontario-grid",
        title="Ontario Grid (IESO public data)",
        instructions=INSTRUCTIONS,
        version="0.1.0",
    )

    async def _required(path: str, what: str) -> bytes:
        data = await fetch(path)
        if data is None:
            raise ToolError(f"The IESO hasn't published {what} yet ({path}).")
        return data

    @mcp.tool(title="Current grid status", annotations=READ_ONLY, structured_output=True)
    async def get_current_grid_status() -> dict[str, Any]:
        """Latest 5-minute Ontario demand (MW) and Ontario zonal price ($/MWh).

        Looks at the current market hour and steps back up to three hours to the most
        recent interval that has both numbers published.
        """
        d, h = market_time.current_hour_ending()
        warnings: list[str] = []
        for _ in range(4):
            totals_xml = await fetch(ieso.realtime_totals_path(d, h))
            price_xml = await fetch(ieso.zonal_price_path(d, h))
            if totals_xml and price_xml:
                totals, prices = parse_realtime_totals(totals_xml), parse_zonal_price(price_xml)
                warnings += totals.warnings + prices.warnings
                demand = {r.interval: r.value for r in totals.rows if r.value is not None}
                price = {r.interval: r.value for r in prices.rows if r.value is not None}
                both = sorted(set(demand) & set(price))
                if both:
                    i = both[-1]
                    return {
                        "as_of": market_time.label(d, h, i),
                        "ontario_demand_mw": demand[i],
                        "ontario_zonal_price_per_mwh": price[i],
                        "hour_average_price_so_far": round(sum(price.values()) / len(price), 2),
                        "intervals_published_this_hour": len(both),
                        "note": "Real-time values are preliminary and may be revised.",
                        "warnings": warnings,
                    }
            d, h = market_time.previous_hour(d, h)
        raise ToolError("No real-time interval with both demand and price was found in the last four hours.")

    @mcp.tool(title="Hourly demand for a day", annotations=READ_ONLY, structured_output=True)
    async def get_hourly_demand(date: str) -> dict[str, Any]:
        """Ontario demand and market demand (MW) for each hour of one day, with peak, low and average.

        Args:
            date: Delivery date in market time, ISO format (e.g. 2026-12-01).
        """
        d = _parse_date(date)
        parsed = parse_demand_csv((await _required(ieso.demand_path(d.year), f"demand for {d.year}")).decode())
        rows = sorted((r for r in parsed.rows if r.delivery_date == d), key=lambda r: r.hour)
        if not rows:
            raise ToolError(f"No hourly demand for {d} yet. The demand file is updated a few times a day.")
        return {
            "date": d.isoformat(),
            "summary": analytics.demand_stats(rows),
            "hours": [
                {"hour_ending": r.hour, "ontario_demand_mw": r.ontario_demand_mw, "market_demand_mw": r.market_demand_mw}
                for r in rows
            ],
            "warnings": parsed.warnings[:10],
        }

    @mcp.tool(title="Generation mix", annotations=READ_ONLY, structured_output=True)
    async def get_generation_mix(date: str, hour_ending: int | None = None) -> dict[str, Any]:
        """Output by fuel (nuclear, hydro, gas, wind, solar, biofuel, other) for a day or one hour,
        with the clean (non-emitting) share and an estimated carbon intensity in g CO2e/kWh.

        Args:
            date: Delivery date in market time, ISO format. Usually yesterday or earlier.
            hour_ending: Optional hour ending, 1 to 24. Leave out for the whole day.
        """
        d = _parse_date(date)
        if hour_ending is not None and not 1 <= hour_ending <= 24:
            raise ToolError("hour_ending must be between 1 and 24.")
        parsed = parse_gen_output_by_fuel(
            await _required(ieso.gen_by_fuel_path(d.year), f"generation by fuel for {d.year}")
        )
        rows = [r for r in parsed.rows if r.delivery_date == d and (hour_ending is None or r.hour == hour_ending)]
        if not rows:
            latest = max((r.delivery_date for r in parsed.rows), default=None)
            raise ToolError(
                f"No generation-by-fuel data for {d}{f' HE{hour_ending}' if hour_ending else ''}. "
                f"This report is published daily for the previous day; the latest day available is {latest}."
            )
        mix = analytics.fuel_mix(rows)
        mix["date"] = d.isoformat()
        mix["hour_ending"] = hour_ending
        mix["note"] = "Carbon intensity is an estimate from IPCC AR5 median life-cycle factors; it leans low."
        if hour_ending is None and mix["hours_covered"] < 24:
            mix["note"] += f" Partial day: only {mix['hours_covered']} hours published."
        return mix

    @mcp.tool(title="Find demand peaks", annotations=READ_ONLY, structured_output=True)
    async def find_demand_peaks(start_date: str, end_date: str, top_n: int = 5) -> dict[str, Any]:
        """The highest-demand hours in a date range (at most one per day), up to 366 days.

        Args:
            start_date: First day, ISO format.
            end_date: Last day (inclusive), ISO format.
            top_n: How many peaks to return, 1 to 20.
        """
        start, end = _parse_date(start_date, "start_date"), _parse_date(end_date, "end_date")
        if end < start:
            raise ToolError("end_date must be on or after start_date.")
        if (end - start).days + 1 > MAX_RANGE_DAYS:
            raise ToolError(f"The range can be at most {MAX_RANGE_DAYS} days.")
        if not 1 <= top_n <= 20:
            raise ToolError("top_n must be between 1 and 20.")
        rows, warnings = [], []
        for year in range(start.year, end.year + 1):
            parsed = parse_demand_csv((await _required(ieso.demand_path(year), f"demand for {year}")).decode())
            rows += [r for r in parsed.rows if start <= r.delivery_date <= end]
            warnings += parsed.warnings[:5]
        if not rows:
            raise ToolError(f"No demand data between {start} and {end}.")
        return {
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "days_with_data": len({r.delivery_date for r in rows}),
            "peaks": analytics.top_peaks(rows, top_n),
            "warnings": warnings,
        }

    @mcp.resource(
        "ieso://methodology",
        name="methodology",
        title="Data sources and methodology",
        mime_type="text/markdown",
    )
    def methodology() -> str:
        """Where the numbers come from and how to read them."""
        return METHODOLOGY

    @mcp.prompt(title="Daily grid briefing")
    def daily_grid_briefing(date: str) -> str:
        """A short briefing on one day of Ontario's grid, for a non-technical reader."""
        return (
            f"Write a short briefing on Ontario's electricity grid for {date}, for someone who isn't an energy expert. "
            "Use get_hourly_demand and get_generation_mix for that date. Cover peak demand and when it happened, "
            "the generation mix and clean share, and the estimated carbon intensity. Say plainly if any data is "
            "partial or not yet published, and label the carbon figure as an estimate. Keep it under 200 words."
        )

    return mcp


METHODOLOGY = """\
# Ontario Grid MCP: data and methodology

| Tool | IESO report | Published |
| --- | --- | --- |
| get_current_grid_status | RealtimeTotals, RealtimeOntarioZonalPrice | every 5 minutes |
| get_hourly_demand, find_demand_peaks | PUB_Demand_YYYY.csv | a few times a day |
| get_generation_mix | GenOutputbyFuelHourly | daily, for the previous day |

**Market time.** The IESO uses Eastern Standard Time all year and labels hours 'hour ending' 1 to 24.
HE1 covers 00:00 to 01:00 EST. During daylight saving time, Toronto clocks read one hour later.

**Missing data.** Missing values stay empty instead of becoming zero. The fuel report's quality flag
counts missing metering points; the tools report the total.

**Carbon intensity** is the output-weighted average of IPCC AR5 WGIII Annex III (2014) median
life-cycle factors (g CO2e/kWh): nuclear 12, wind 11, hydro 24, solar 48, biofuel 230, gas 490
(combined cycle). Ontario's gas peakers emit more than that, so the estimate leans low. 'Other' is excluded.

**Not official.** This is an independent project using public IESO data; it is not affiliated with the IESO.
"""


def main() -> None:
    logging.getLogger("httpx").setLevel(logging.WARNING)  # keep stderr quiet; one line per request is noise
    create_server().run()  # stdio, for Claude Desktop and other MCP clients


if __name__ == "__main__":
    main()
