from datetime import date

from ontario_grid_mcp.analytics import demand_stats, fuel_mix, top_peaks
from ontario_grid_mcp.parsers import FuelOutput, HourlyDemand

D = date(2026, 12, 1)


def test_fuel_mix_shares_clean_share_and_intensity():
    rows = [
        FuelOutput(D, 1, "NUCLEAR", 600, 0),
        FuelOutput(D, 1, "GAS", 300, -2),
        FuelOutput(D, 1, "WIND", 100, 0),
        FuelOutput(D, 1, "OTHER", None, 0),
    ]
    m = fuel_mix(rows)
    assert m["total_mwh"] == 1000
    assert m["by_fuel"]["NUCLEAR"]["share_pct"] == 60
    assert m["clean_share_pct"] == 70
    assert m["estimated_carbon_intensity_g_per_kwh"] == round((600 * 12 + 300 * 490 + 100 * 11) / 1000, 1)
    assert m["missing_metering_points"] == 2


def test_fuel_mix_handles_no_data():
    assert fuel_mix([])["total_mwh"] == 0


def test_demand_stats_flags_partial_days():
    rows = [HourlyDemand(D, h, None, 15000 + h) for h in range(1, 11)]
    s = demand_stats(rows)
    assert s["peak_hour_ending"] == 10 and s["is_partial_day"] is True


def test_top_peaks_one_per_day():
    rows = [HourlyDemand(D, 18, None, 20000), HourlyDemand(D, 19, None, 21000), HourlyDemand(date(2026, 12, 2), 18, None, 20500)]
    peaks = top_peaks(rows, 5)
    assert [p["ontario_demand_mw"] for p in peaks] == [21000, 20500]
