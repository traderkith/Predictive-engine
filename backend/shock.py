"""Supply-shock calculator, seeded with historical shocks (data/shocks.json).

The model is deliberately transparent:
  net loss   = barrels lost - spare capacity OPEC can add - emergency stock release
  net share  = net loss / world supply
  fear       = 1.0 (calm market), 1.5 (tense), 2.2 (panic buying like 1973/1979)
  move       = net share x price sensitivity x fear x duration factor
The price sensitivity is fitted to the historical cases, so the answer is
"what history says a shock of this size did", not a forecast.
"""
from __future__ import annotations

import math
import statistics
from functools import lru_cache

from .brain import brain
from .core import load_json

FEAR = {"low": 1.0, "medium": 1.5, "high": 2.2}
WORLD_MBD_NOW = 105.0  # approx. world oil supply in 2026 (estimate)


@lru_cache(maxsize=1)
def cases() -> list[dict]:
    return load_json("shocks.json")["cases"]


def _net_share(lost: float, spare: float, world: float, spr: float = 0.0) -> float:
    covered = min(lost, spare * 0.7 + spr)  # not all spare capacity arrives quickly
    return max(lost - covered, lost * 0.15) / world  # some disruption always gets through


def _duration_factor(days: float) -> float:
    # very short outages move price less; effect saturates after ~3 months
    return 0.35 + 0.65 * (1 - math.exp(-days / 45))


@lru_cache(maxsize=1)
def sensitivity() -> float:
    """% price move per 1% of world supply lost (net), fitted on the cases."""
    ratios = []
    for c in cases():
        share = _net_share(c["lost_mbd"], c["spare_mbd"], c["world_mbd"]) * 100
        denom = share * FEAR[c["fear"]] * _duration_factor(c["duration_days"])
        if denom > 0:
            ratios.append(c["peak_move_pct"] / denom)
    return statistics.median(ratios)


def calculate(lost_mbd: float, days: float, spare_mbd: float, spr_mbd: float = 0.0,
              fear: str = "medium", price: float | None = None) -> dict:
    fear = fear if fear in FEAR else "medium"
    share = _net_share(lost_mbd, spare_mbd, WORLD_MBD_NOW, spr_mbd)
    k = sensitivity()
    central = share * 100 * k * FEAR[fear] * _duration_factor(days)
    low, high = central * 0.5, central * 1.8  # wide band: history is very noisy
    # nearest historical cases by gross share of world supply and spare cushion
    target = (lost_mbd / WORLD_MBD_NOW, spare_mbd / max(lost_mbd, 0.01))
    ranked = sorted(cases(), key=lambda c: abs(c["lost_mbd"] / c["world_mbd"] - target[0]) * 10
                    + abs(min(c["spare_mbd"] / c["lost_mbd"], 3) - min(target[1], 3)) * 0.5)
    analogues = []
    for c in ranked[:3]:
        analogues.append({**c, "share_pct": round(c["lost_mbd"] / c["world_mbd"] * 100, 1),
                          "book_rules": brain().get(c["sources"])})
    covered = min(lost_mbd, spare_mbd * 0.7 + spr_mbd)
    warnings = []
    if spare_mbd < lost_mbd:
        warnings.append("Spare capacity is smaller than the loss: history says this is when spikes get big (1973, 1979, 2011).")
    if fear == "high":
        warnings.append("Panic buying multiplies the move (1979: a 3% loss gave +126%).")
    warnings.append("Buy the rumour, sell the war: in 1990 and 2003 prices peaked before or at the start of fighting.")
    out = {
        "inputs": {"lost_mbd": lost_mbd, "days": days, "spare_mbd": spare_mbd, "spr_mbd": spr_mbd, "fear": fear},
        "net_loss_mbd": round(max(lost_mbd - covered, lost_mbd * 0.15), 2),
        "net_share_pct": round(share * 100, 2),
        "move_pct": {"low": round(low, 1), "central": round(central, 1), "high": round(high, 1)},
        "sensitivity": round(k, 2),
        "analogues": analogues,
        "warnings": warnings,
        "rules": brain().match("supply disruption spare capacity outage price spike inventories", limit=4),
    }
    if price:
        out["price"] = {"now": price, **{k2: round(price * (1 + v / 100), 2) for k2, v in out["move_pct"].items()}}
    return out


PRESETS = [
    {"name": "Hormuz partly blocked (25% of flows, 1 month)", "lost_mbd": 5.0, "days": 30, "fear": "high"},
    {"name": "Abqaiq-style strike on Saudi processing (2 weeks)", "lost_mbd": 5.0, "days": 14, "fear": "medium"},
    {"name": "Russian Baltic ports hit by drones (1 week)", "lost_mbd": 1.0, "days": 7, "fear": "medium"},
    {"name": "Libya shut-in (3 months)", "lost_mbd": 0.8, "days": 90, "fear": "low"},
    {"name": "Iran exports stopped by enforcement (6 months)", "lost_mbd": 1.5, "days": 180, "fear": "medium"},
    {"name": "US Gulf hurricane (10 days)", "lost_mbd": 1.2, "days": 10, "fear": "low"},
]
