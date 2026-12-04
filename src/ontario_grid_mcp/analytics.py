"""Small, pure calculations over parsed IESO data."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from statistics import mean

from .parsers import FuelOutput, HourlyDemand

# Median life-cycle emission factors, g CO2e per kWh, from IPCC AR5 WGIII Annex III (2014).
# Gas uses the combined-cycle figure; Ontario's peaking plants emit more, so the estimate leans low.
# "OTHER" has no single factor and is left out of the intensity estimate.
EMISSION_FACTORS_G_PER_KWH = {
    "NUCLEAR": 12,
    "WIND": 11,
    "HYDRO": 24,
    "SOLAR": 48,
    "BIOFUEL": 230,
    "GAS": 490,
}
NON_EMITTING = {"NUCLEAR", "HYDRO", "WIND", "SOLAR"}


def fuel_mix(rows: Iterable[FuelOutput]) -> dict:
    """Total output by fuel, its share, the clean share and an estimated carbon intensity."""
    totals: dict[str, float] = defaultdict(float)
    missing_points = 0
    hours = set()
    for r in rows:
        hours.add((r.delivery_date, r.hour))
        if r.output_mw is not None:
            totals[r.fuel] += r.output_mw
        if r.quality < 0:
            missing_points += -r.quality
    total = sum(totals.values())
    if total <= 0:
        return {"hours_covered": len(hours), "total_mwh": 0, "by_fuel": {}, "note": "No output data for this period."}

    by_fuel = {
        f: {"mwh": round(v, 1), "share_pct": round(100 * v / total, 1)}
        for f, v in sorted(totals.items(), key=lambda kv: -kv[1])
    }
    clean = sum(v for f, v in totals.items() if f in NON_EMITTING)
    counted = {f: v for f, v in totals.items() if f in EMISSION_FACTORS_G_PER_KWH}
    intensity = sum(EMISSION_FACTORS_G_PER_KWH[f] * v for f, v in counted.items()) / sum(counted.values())
    return {
        "hours_covered": len(hours),
        "total_mwh": round(total, 1),
        "by_fuel": by_fuel,
        "clean_share_pct": round(100 * clean / total, 1),
        "estimated_carbon_intensity_g_per_kwh": round(intensity, 1),
        "missing_metering_points": missing_points,
    }


def demand_stats(rows: list[HourlyDemand]) -> dict:
    vals = [(r.hour, r.ontario_demand_mw) for r in rows if r.ontario_demand_mw is not None]
    if not vals:
        return {"hours_reported": 0}
    peak = max(vals, key=lambda v: v[1])
    low = min(vals, key=lambda v: v[1])
    return {
        "hours_reported": len(vals),
        "peak_mw": peak[1],
        "peak_hour_ending": peak[0],
        "min_mw": low[1],
        "min_hour_ending": low[0],
        "average_mw": round(mean(v for _, v in vals), 1),
        "is_partial_day": len(vals) < 24,
    }


def top_peaks(rows: list[HourlyDemand], n: int) -> list[dict]:
    """The n highest-demand hours, at most one per day so a single hot day doesn't fill the list."""
    best_per_day: dict = {}
    for r in rows:
        if r.ontario_demand_mw is None:
            continue
        cur = best_per_day.get(r.delivery_date)
        if cur is None or r.ontario_demand_mw > cur.ontario_demand_mw:
            best_per_day[r.delivery_date] = r
    ranked = sorted(best_per_day.values(), key=lambda r: -r.ontario_demand_mw)[:n]
    return [
        {"date": r.delivery_date.isoformat(), "hour_ending": r.hour, "ontario_demand_mw": r.ontario_demand_mw}
        for r in ranked
    ]
