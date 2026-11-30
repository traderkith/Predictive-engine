"""Commitments of Traders (CFTC, US government, free).

Disaggregated futures-only report. Released Fridays 3:30 PM US Eastern
with positions as of the Tuesday before.
"""
from __future__ import annotations

from ..core import fetch, store

URL = "https://publicreporting.cftc.gov/resource/72hh-3qpy.json"
MARKETS = {
    "wti": ("067651", "WTI crude (NYMEX)"),
    "brent": ("06765T", "Brent last day (NYMEX)"),
}


def _int(row: dict, key: str) -> int:
    try:
        return int(float(row.get(key) or 0))
    except ValueError:
        return 0


def summarise(rows: list[dict]) -> dict:
    """rows newest first -> net positions, change and a 3-year crowding percentile."""
    hist = []
    for r in reversed(rows):
        oi = _int(r, "open_interest_all")
        mm = _int(r, "m_money_positions_long_all") - _int(r, "m_money_positions_short_all")
        prod = _int(r, "prod_merc_positions_long") - _int(r, "prod_merc_positions_short")
        swap = _int(r, "swap_positions_long_all") - _int(r, "swap__positions_short_all")
        hist.append({
            "date": r["report_date_as_yyyy_mm_dd"][:10], "open_interest": oi,
            "managed_money_net": mm, "producer_net": prod, "swap_net": swap,
            "mm_long": _int(r, "m_money_positions_long_all"), "mm_short": _int(r, "m_money_positions_short_all"),
        })
    if not hist:
        return {}
    last = hist[-1]
    nets = [h["managed_money_net"] for h in hist]
    rank = sum(1 for n in nets if n <= last["managed_money_net"]) / len(nets) * 100
    if rank >= 85:
        crowd = "Money managers crowded long: upside fuel is used up, sharp drops more likely on bad news."
    elif rank <= 15:
        crowd = "Money managers crowded short: short-covering rallies are likely on any supply scare."
    else:
        crowd = "Positioning is not extreme."
    return {
        "latest": last,
        "change_week": last["managed_money_net"] - hist[-2]["managed_money_net"] if len(hist) > 1 else None,
        "percentile_3y": round(rank),
        "reading": crowd,
        "history": hist,
    }


async def refresh_cot() -> None:
    out = {}
    for name, (code, label) in MARKETS.items():
        r = await fetch(URL, params={
            "cftc_contract_market_code": code,
            "$order": "report_date_as_yyyy_mm_dd DESC",
            "$limit": "156",
        })
        out[name] = {"label": label, **summarise(r.json())}
    store.put("cot", out, source="CFTC disaggregated futures report", latency="weekly (Fri 3:30 PM US Eastern, data as of Tue)")
