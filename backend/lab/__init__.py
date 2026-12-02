"""Strategy test lab: tests the books' rules on 40 years of free oil price history."""
from __future__ import annotations

import asyncio

from ..core import store
from . import engine, history

SOURCE = "EIA price and stock history, CFTC COT history (free); your events list"


def _curve_now() -> int | None:
    c = (store.get("curve").data or {}).get("brent")
    return {"backwardation": 1, "contango": -1}.get(c.get("shape")) if c else None


async def refresh_lab() -> None:
    """Score every rule from the saved history first (fast), then fetch newer history and score again."""
    store.put("lab", await asyncio.to_thread(engine.run, _curve_now()), source=SOURCE, latency="daily")
    notes = await history.download()
    store.put("lab", await asyncio.to_thread(engine.run, _curve_now()), source=SOURCE, latency="daily",
              note=("Using saved history for: " + "; ".join(notes)) if notes else "")
