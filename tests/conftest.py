from datetime import date
from pathlib import Path

import pytest

from ontario_grid_mcp import market_time, server

FIXTURES = Path(__file__).parent / "fixtures"


class FakeFetcher:
    """Serves saved IESO files by path and records what was requested."""

    def __init__(self):
        self.calls = []

    async def __call__(self, path: str):
        self.calls.append(path)
        f = FIXTURES / path.split("/")[-1]
        return f.read_bytes() if f.exists() else None


@pytest.fixture
def fetcher():
    return FakeFetcher()


@pytest.fixture
def mcp_server(fetcher, monkeypatch):
    # Freeze "now" at 2026-12-03 HE20, the hour the real-time fixtures come from.
    monkeypatch.setattr(market_time, "current_hour_ending", lambda now=None: (date(2026, 12, 3), 20))
    return server.create_server(fetcher)
