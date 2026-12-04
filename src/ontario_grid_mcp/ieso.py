"""Fetching IESO reports.

The server only ever requests files from the IESO's public reports site. Tools take
dates and numbers, never URLs, so a model can't be steered into fetching anything else.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from datetime import date

import httpx

BASE_URL = "https://reports-public.ieso.ca/public"
MAX_BYTES = 40 * 1024 * 1024  # the yearly fuel file is roughly 8 MB by December

Fetcher = Callable[[str], Awaitable[bytes | None]]
"""Takes a path under BASE_URL; returns the file, or None if it doesn't exist (404)."""


def realtime_totals_path(d: date, hour: int) -> str:
    return f"RealtimeTotals/PUB_RealtimeTotals_{d:%Y%m%d}{hour:02d}.xml"


def zonal_price_path(d: date, hour: int) -> str:
    return f"RealtimeOntarioZonalPrice/PUB_RealtimeOntarioZonalPrice_{d:%Y%m%d}{hour:02d}.xml"


def demand_path(year: int) -> str:
    return f"Demand/PUB_Demand_{year}.csv"


def gen_by_fuel_path(year: int) -> str:
    return f"GenOutputbyFuelHourly/PUB_GenOutputbyFuelHourly_{year}.xml"


class IesoClient:
    """An HTTP fetcher with retries and a small time-based cache.

    Yearly files change a few times a day, and real-time files every 5 minutes, so a
    short cache keeps repeated questions in one conversation from re-downloading them.
    """

    def __init__(self, ttl_seconds: float = 300, timeout: float = 30, retries: int = 2):
        self._ttl = ttl_seconds
        self._retries = retries
        self._cache: dict[str, tuple[float, bytes | None]] = {}
        self._lock = asyncio.Lock()
        self._http = httpx.AsyncClient(
            base_url=BASE_URL,
            timeout=timeout,
            follow_redirects=False,
            headers={"User-Agent": "ontario-grid-mcp (github.com/RamjeU/ontario-grid-mcp)"},
        )

    async def __call__(self, path: str) -> bytes | None:
        if ".." in path or path.startswith("/") or "://" in path:
            raise ValueError("invalid report path")
        async with self._lock:
            hit = self._cache.get(path)
            if hit and time.monotonic() - hit[0] < self._ttl:
                return hit[1]
        data = await self._get(path)
        async with self._lock:
            self._cache[path] = (time.monotonic(), data)
        return data

    async def _get(self, path: str) -> bytes | None:
        last: Exception | None = None
        for attempt in range(self._retries + 1):
            try:
                r = await self._http.get(f"/{path}")
                if r.status_code == 404:
                    return None
                r.raise_for_status()
                if len(r.content) > MAX_BYTES:
                    raise ValueError(f"{path} is larger than {MAX_BYTES} bytes")
                return r.content
            except (httpx.TransportError, httpx.HTTPStatusError) as exc:
                last = exc
                if attempt < self._retries:
                    await asyncio.sleep(0.5 * 2**attempt)
        raise ConnectionError(f"Couldn't reach the IESO reports site for {path}: {last}")

    async def aclose(self) -> None:
        await self._http.aclose()
