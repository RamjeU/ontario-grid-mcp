"""Parsers for IESO public market reports.

Every parser is tolerant: a malformed row is skipped and described in ``warnings``
instead of failing the whole file. Missing values are kept as ``None``, never as zero,
so a gap in the data can't be mistaken for a real reading.

XML is parsed with ``defusedxml``, which rejects DTDs and external entities (XXE).
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from datetime import date

from defusedxml import ElementTree as ET

NS = "{http://www.ieso.ca/schema}"


@dataclass
class Parsed:
    """A parser result: the rows that parsed cleanly, plus warnings for the ones that didn't."""

    rows: list
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class IntervalReading:
    """One 5-minute interval (1 to 12) of a delivery hour."""

    delivery_date: date
    hour: int  # hour ending, 1 to 24, in market time (EST)
    interval: int
    value: float | None


@dataclass(frozen=True)
class HourlyDemand:
    delivery_date: date
    hour: int
    market_demand_mw: float | None
    ontario_demand_mw: float | None


@dataclass(frozen=True)
class FuelOutput:
    delivery_date: date
    hour: int
    fuel: str
    output_mw: float | None
    quality: int  # IESO quality flag: 0 is complete, negative counts missing metering points


def _num(text: str | None) -> float | None:
    if text is None or not text.strip():
        return None
    return float(text)


def _root(xml: bytes):
    return ET.fromstring(xml, forbid_dtd=True, forbid_entities=True, forbid_external=True)


def _header(body) -> tuple[date, int]:
    d = date.fromisoformat(body.findtext(f"{NS}DeliveryDate"))
    h = int(body.findtext(f"{NS}DeliveryHour"))
    if not 1 <= h <= 24:
        raise ValueError(f"delivery hour {h} out of range")
    return d, h


def parse_realtime_totals(xml: bytes) -> Parsed:
    """RealtimeTotals: Ontario demand for each 5-minute interval of one hour."""
    body = _root(xml).find(f"{NS}DocBody")
    d, h = _header(body)
    out = Parsed(rows=[])
    for ie in body.iter(f"{NS}IntervalEnergy"):
        try:
            interval = int(ie.findtext(f"{NS}Interval"))
            value = None
            for mq in ie.iter(f"{NS}MQ"):
                if (mq.findtext(f"{NS}MarketQuantity") or "").strip().upper() == "ONTARIO DEMAND":
                    value = _num(mq.findtext(f"{NS}EnergyMW"))
            out.rows.append(IntervalReading(d, h, interval, value))
        except (TypeError, ValueError) as exc:
            out.warnings.append(f"RealtimeTotals {d} HE{h}: skipped an interval ({exc})")
    return out


def parse_zonal_price(xml: bytes) -> Parsed:
    """RealtimeOntarioZonalPrice: the Ontario zonal price ($/MWh) for each 5-minute interval.

    Intervals that haven't happened yet are published as empty tags, which become ``None``.
    """
    body = _root(xml).find(f"{NS}DocBody")
    d, h = _header(body)
    out = Parsed(rows=[])
    for zp in body.iter(f"{NS}ZonalPrice"):
        try:
            interval = int(zp.findtext(f"{NS}Interval"))
            out.rows.append(IntervalReading(d, h, interval, _num(zp.findtext(f"{NS}LmpCap"))))
        except (TypeError, ValueError) as exc:
            out.warnings.append(f"ZonalPrice {d} HE{h}: skipped an interval ({exc})")
    return out


def parse_demand_csv(text: str) -> Parsed:
    """PUB_Demand_YYYY.csv: hourly market and Ontario demand for a whole year.

    The file starts with a few ``\\``-prefixed comment lines before the real header.
    """
    lines = [ln for ln in text.splitlines() if ln.strip() and not ln.startswith("\\")]
    out = Parsed(rows=[])
    for i, rec in enumerate(csv.DictReader(io.StringIO("\n".join(lines)))):
        try:
            out.rows.append(
                HourlyDemand(
                    delivery_date=date.fromisoformat(rec["Date"].strip()),
                    hour=int(rec["Hour"]),
                    market_demand_mw=_num(rec.get("Market Demand")),
                    ontario_demand_mw=_num(rec.get("Ontario Demand")),
                )
            )
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            out.warnings.append(f"Demand CSV row {i + 1}: skipped ({exc})")
    return out


def parse_gen_output_by_fuel(xml: bytes) -> Parsed:
    """GenOutputbyFuelHourly: hourly output by fuel type for a whole year."""
    body = _root(xml).find(f"{NS}DocBody")
    out = Parsed(rows=[])
    for day in body.iter(f"{NS}DailyData"):
        try:
            d = date.fromisoformat(day.findtext(f"{NS}Day"))
        except (TypeError, ValueError) as exc:
            out.warnings.append(f"GenOutput: skipped a day with a bad date ({exc})")
            continue
        for hd in day.iter(f"{NS}HourlyData"):
            try:
                h = int(hd.findtext(f"{NS}Hour"))
            except (TypeError, ValueError) as exc:
                out.warnings.append(f"GenOutput {d}: skipped an hour ({exc})")
                continue
            for ft in hd.iter(f"{NS}FuelTotal"):
                try:
                    ev = ft.find(f"{NS}EnergyValue")
                    out.rows.append(
                        FuelOutput(
                            delivery_date=d,
                            hour=h,
                            fuel=(ft.findtext(f"{NS}Fuel") or "").strip().upper(),
                            output_mw=_num(ev.findtext(f"{NS}Output")) if ev is not None else None,
                            quality=int(ev.findtext(f"{NS}OutputQuality") or 0) if ev is not None else 0,
                        )
                    )
                except (TypeError, ValueError) as exc:
                    out.warnings.append(f"GenOutput {d} HE{h}: skipped a fuel row ({exc})")
    return out
