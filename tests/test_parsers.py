from datetime import date

import pytest
from defusedxml import DTDForbidden, EntitiesForbidden

from ontario_grid_mcp.parsers import (
    parse_demand_csv,
    parse_gen_output_by_fuel,
    parse_realtime_totals,
    parse_zonal_price,
)

from .conftest import FIXTURES


def test_realtime_totals_reads_ontario_demand_per_interval():
    p = parse_realtime_totals((FIXTURES / "PUB_RealtimeTotals_2026120320.xml").read_bytes())
    assert p.warnings == []
    first = p.rows[0]
    assert (first.delivery_date, first.hour, first.interval, first.value) == (date(2026, 12, 3), 20, 1, 18447.5)


def test_zonal_price_keeps_unpublished_intervals_as_none():
    p = parse_zonal_price((FIXTURES / "PUB_RealtimeOntarioZonalPrice_2026120320.xml").read_bytes())
    assert len(p.rows) == 12
    assert p.rows[0].value == 46.18
    assert all(r.value is None for r in p.rows[4:])  # intervals 5-12 hadn't happened yet


def test_demand_csv_skips_comment_lines():
    p = parse_demand_csv((FIXTURES / "PUB_Demand_2026.csv").read_text())
    assert p.warnings == []
    assert {r.delivery_date for r in p.rows} == {date(2026, 12, 1), date(2026, 12, 2)}
    assert all(1 <= r.hour <= 24 for r in p.rows)


def test_demand_csv_skips_bad_rows_without_failing():
    text = "Date,Hour,Market Demand,Ontario Demand\n2026-12-01,1,19000,16000\nnot-a-date,2,1,1\n2026-12-01,3,,15000\n"
    p = parse_demand_csv(text)
    assert len(p.rows) == 2 and len(p.warnings) == 1
    assert p.rows[1].market_demand_mw is None  # empty stays None, not zero


def test_gen_output_parses_fuels_and_quality_flags():
    p = parse_gen_output_by_fuel((FIXTURES / "PUB_GenOutputbyFuelHourly_2026.xml").read_bytes())
    assert p.warnings == []
    fuels = {r.fuel for r in p.rows}
    assert {"NUCLEAR", "GAS", "HYDRO", "WIND", "SOLAR", "BIOFUEL", "OTHER"} <= fuels
    assert len(p.rows) == 2 * 24 * 7


@pytest.mark.parametrize(
    "payload, error",
    [
        (b'<?xml version="1.0"?><!DOCTYPE d [<!ENTITY x "y">]><d>&x;</d>', (DTDForbidden, EntitiesForbidden)),
        (b'<?xml version="1.0"?><!DOCTYPE d SYSTEM "file:///etc/passwd"><d/>', (DTDForbidden,)),
    ],
)
def test_xml_parsing_blocks_dtds_and_entities(payload, error):
    with pytest.raises(error):
        parse_realtime_totals(payload)
