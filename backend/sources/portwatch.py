"""Strait transit counts from IMF PortWatch (IMF + University of Oxford, free).

Daily number of tankers passing each chokepoint, from satellite AIS,
published with a few days' delay. We compare the last 7 days with the
previous 90 days to flag anomalies.
"""
from __future__ import annotations

import datetime as dt
import statistics
import time

from ..core import fetch, log, store
from ..geo import assets

BASE = "https://services9.arcgis.com/weJ1QsnbMYJlCHdG/arcgis/rest/services"
DAILY = f"{BASE}/Daily_Chokepoints_Data/FeatureServer/0/query"
META = f"{BASE}/PortWatch_chokepoints_database/FeatureServer/0/query"


def _ok(r) -> bool:  # ArcGIS returns HTTP 200 with an "error" body when throttled
    try:
        return "error" not in r.json()
    except ValueError:
        return False


def _date(v) -> str:
    if isinstance(v, (int, float)):
        return dt.datetime.fromtimestamp(v / 1000, dt.timezone.utc).date().isoformat()
    return str(v)[:10]


def assess(series: list[tuple[str, float]], yearly_baseline: float | None) -> dict:
    """series: [(date, tankers)] oldest first."""
    if not series:
        base = yearly_baseline
        return {"last7": None, "normal": round(base, 1) if base else None, "change_pct": None,
                "level": "unknown", "reading": "No daily data from IMF PortWatch yet (it retries every 30 minutes). "
                "Normal is the yearly average."}
    vals = [v for _, v in series]
    last7 = statistics.mean(vals[-7:])
    prior = vals[-97:-7] if len(vals) > 20 else []
    normal = statistics.mean(prior) if prior else yearly_baseline
    change = (last7 - normal) / normal * 100 if normal else None
    level, reading = "green", "Traffic is normal."
    if change is not None:
        if change <= -30:
            level, reading = "red", f"Tanker transits {abs(change):.0f}% below normal over the last 7 days."
        elif change <= -15:
            level, reading = "orange", f"Tanker transits {abs(change):.0f}% below normal; watch for a cause."
        elif change >= 25:
            level, reading = "orange", f"Tanker transits {change:.0f}% above normal (possible rerouting)."
        else:
            reading = f"Within normal range ({change:+.0f}% vs the previous 90 days)."
    return {"last7": round(last7, 1), "normal": round(normal, 1) if normal else None,
            "change_pct": round(change, 1) if change is not None else None, "level": level, "reading": reading}


async def _yearly_baselines() -> dict[str, float]:
    r = await fetch(META, params={"where": "1=1", "outFields": "portid,vessel_count_tanker",
                                  "returnGeometry": "false", "f": "json"}, ok_check=_ok)
    return {f["attributes"]["portid"]: f["attributes"]["vessel_count_tanker"] / 365.0
            for f in r.json().get("features", []) if f["attributes"].get("vessel_count_tanker")}


async def _daily(portid: str, since: dt.date) -> list[tuple[str, float]]:
    r = await fetch(DAILY, params={
        "where": f"portid='{portid}' AND date >= DATE '{since.isoformat()}'",
        "outFields": "date,n_tanker,capacity_tanker",
        "orderByFields": "date ASC", "returnGeometry": "false", "f": "json",
    }, ok_check=_ok, retries=2)
    feats = r.json().get("features", [])
    return [(_date(f["attributes"]["date"]), float(f["attributes"]["n_tanker"] or 0)) for f in feats]


async def refresh_straits() -> None:
    since = dt.date.today() - dt.timedelta(days=130)
    try:
        baselines = await _yearly_baselines()
    except Exception as exc:  # noqa: BLE001
        log.warning("PortWatch baselines failed: %s", exc)
        baselines = {}
    out, failures = [], 0
    prev = {s["id"]: s for s in (store.get("straits").data or [])}
    now = time.time()
    for s in assets()["straits"]:
        old = prev.get(s["id"]) or {}
        fetched = old.get("fetched_at", 0)
        if old.get("series") and now - fetched < 6 * 3600:
            series = old["series"]  # fresh enough: PortWatch updates once a day
        else:
            try:
                series = await _daily(s["id"], since)
                fetched = now
            except Exception as exc:  # noqa: BLE001
                failures += 1
                log.warning("PortWatch daily %s failed: %s", s["id"], exc)
                series = old.get("series") or []
        out.append({**{k: v for k, v in s.items() if k != "ais_box"}, "series": series[-120:], "fetched_at": fetched,
                    "latest_date": series[-1][0] if series else None,
                    **assess(series, baselines.get(s["id"]))})
    if failures == len(out) and not baselines:
        raise RuntimeError("IMF PortWatch did not answer (it throttles sometimes); keeping last data")
    note = f"{failures} strait(s) kept older data because PortWatch did not answer." if failures else ""
    store.put("straits", out, source="IMF PortWatch daily chokepoint transits", latency="daily, 3-5 days lag", note=note)
