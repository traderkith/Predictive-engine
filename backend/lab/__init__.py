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


async def refresh_playbook() -> None:
    """Re-check the playbook setups against the latest prices (heavy research re-runs once a day)."""
    from . import playbook
    store.put("playbook", await asyncio.to_thread(playbook.refresh), source="Research desk: 27 tested hypotheses",
              latency="checked every 5 minutes")


async def refresh_forecasts() -> None:
    """Log the desks' calls, score the ones that came due, and keep the history scorecard (rebuilt daily)."""
    from . import forecasts
    store.put("forecasts", await asyncio.to_thread(forecasts.refresh), source="Forecast log: desks' calls, scored with the Brier score",
              latency="checked every 5 minutes")
