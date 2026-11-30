"""US inventories and production from the EIA (US government, free).

With your own free EIA key in .env (EIA_API_KEY) we use the EIA API.
Without one, we read the same weekly numbers from EIA's public history
pages, which need no key. OPEC production by country needs the key.
"""
from __future__ import annotations

import datetime as dt
import html
import re
import statistics

from ..core import env, fetch, store

SERIES = {
    "crude": ("WCESTUS1", "Commercial crude stocks (ex SPR)", "thousand barrels"),
    "cushing": ("W_EPC0_SAX_YCUOK_MBBL", "Cushing, Oklahoma crude stocks (WTI hub)", "thousand barrels"),
    "spr": ("WCSSTUS1", "Strategic Petroleum Reserve", "thousand barrels"),
    "gasoline": ("WGTSTUS1", "Gasoline stocks", "thousand barrels"),
    "distillate": ("WDISTUS1", "Distillate stocks (diesel, heating oil)", "thousand barrels"),
    "production": ("WCRFPUS2", "US crude oil production", "thousand barrels per day"),
    "refinery_util": ("WPULEUS3", "Refinery utilisation", "percent"),
}

LEAF = "https://www.eia.gov/dnav/pet/hist/LeafHandler.ashx"
API = "https://api.eia.gov/v2/seriesid/PET.{sid}.W"


def parse_leaf_html(text: str) -> list[tuple[str, float]]:
    """Parse an EIA weekly history page into [(YYYY-MM-DD, value)]."""
    out: list[tuple[str, float]] = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", text, re.S):
        m = re.search(r"class='B6'>(?:&nbsp;|\s)*(\d{4})-(\w{3})", row)
        if not m:
            continue
        year = int(m.group(1))
        month = dt.datetime.strptime(m.group(2), "%b").month
        cells = re.findall(r"class='B5'>([^<]*)</td>\s*<td class='B3'>([^<]*)</td>", row)
        for date_s, val_s in cells:
            date_s = html.unescape(date_s).strip()
            val_s = html.unescape(val_s).replace(",", "").strip()
            if not date_s or not val_s:
                continue
            mm, dd = (int(x) for x in date_s.split("/"))
            yy = year if not (month == 1 and mm == 12) else year - 1  # week ending in late Dec listed under Jan
            try:
                out.append((f"{yy}-{mm:02d}-{dd:02d}", float(val_s)))
            except ValueError:
                continue
    out.sort()
    return out


async def _series(sid: str) -> list[tuple[str, float]]:
    key = env("EIA_API_KEY")
    if key:
        r = await fetch(API.format(sid=sid), params={"api_key": key, "length": 400,
                                                      "sort[0][column]": "period", "sort[0][direction]": "desc"})
        rows = r.json()["response"]["data"]
        return sorted((d["period"], float(d["value"])) for d in rows if d.get("value") is not None)
    r = await fetch(LEAF, params={"n": "PET", "s": sid, "f": "W"}, headers={"User-Agent": "Mozilla/5.0"})
    return parse_leaf_html(r.text)


def summarise(series: list[tuple[str, float]]) -> dict:
    """Latest value, weekly change, and position versus the 5-year range for the same week."""
    if not series:
        return {}
    last_d, last_v = series[-1]
    prev_v = series[-2][1] if len(series) > 1 else None
    last_date = dt.date.fromisoformat(last_d)
    same_week = []
    for y in range(1, 6):
        target = last_date.replace(year=last_date.year - y)
        near = [v for d, v in series if abs((dt.date.fromisoformat(d) - target).days) <= 3]
        if near:
            same_week.append(near[0])
    five = None
    if len(same_week) >= 3:
        avg = statistics.mean(same_week)
        five = {"avg": round(avg, 1), "min": min(same_week), "max": max(same_week),
                "vs_avg_pct": round((last_v - avg) / avg * 100, 1)}
    return {
        "date": last_d, "value": last_v,
        "change": round(last_v - prev_v, 1) if prev_v is not None else None,
        "five_year": five,
        "history": series[-260:],
    }


async def refresh_eia() -> None:
    out = {}
    for name, (sid, label, unit) in SERIES.items():
        s = await _series(sid)
        out[name] = {"label": label, "unit": unit, "series_id": sid, **summarise(s)}
    src = "EIA API" if env("EIA_API_KEY") else "EIA weekly history pages (no key needed)"
    store.put("eia", out, source=src, latency="weekly (Wed 10:30 US Eastern)")


# ---------- OPEC production by member (needs the free EIA key) ----------
OPEC_MEMBERS = {
    "SAU": "Saudi Arabia", "IRQ": "Iraq", "ARE": "UAE", "KWT": "Kuwait", "IRN": "Iran",
    "VEN": "Venezuela", "NGA": "Nigeria", "LBY": "Libya", "DZA": "Algeria", "COG": "Congo",
    "GAB": "Gabon", "GNQ": "Equatorial Guinea",
}
OPEC_PLUS_PARTNERS = {
    "RUS": "Russia", "KAZ": "Kazakhstan", "OMN": "Oman", "AZE": "Azerbaijan", "MYS": "Malaysia",
    "BHR": "Bahrain", "BRN": "Brunei", "SDN": "Sudan", "SDS": "South Sudan", "MEX": "Mexico",
}


async def refresh_opec_production() -> None:
    key = env("EIA_API_KEY")
    if not key:
        store.fail("opec_production", "Needs a free EIA key (see README, step 4).",
                   source="EIA international data", latency="monthly",
                   note="Add EIA_API_KEY to .env to see production by OPEC+ country.")
        return
    countries = {**OPEC_MEMBERS, **OPEC_PLUS_PARTNERS}
    params: list[tuple[str, str]] = [
        ("api_key", key), ("frequency", "monthly"), ("data[0]", "value"),
        ("facets[productId][]", "57"), ("facets[activityId][]", "1"), ("facets[unit][]", "TBPD"),
        ("sort[0][column]", "period"), ("sort[0][direction]", "desc"), ("length", "5000"),
        ("start", (dt.date.today() - dt.timedelta(days=500)).strftime("%Y-%m")),
    ]
    params += [("facets[countryRegionId][]", c) for c in countries]
    r = await fetch("https://api.eia.gov/v2/international/data/", params=params)  # type: ignore[arg-type]
    rows = r.json()["response"]["data"]
    by: dict[str, list[tuple[str, float]]] = {}
    for d in rows:
        if d.get("value") in (None, "", "--", "NA"):
            continue
        by.setdefault(d["countryRegionId"], []).append((d["period"], float(d["value"])))
    out = []
    for iso, name in countries.items():
        s = sorted(by.get(iso, []))
        if not s:
            continue
        last = s[-1]
        yr = next((v for p, v in s if p == f"{int(last[0][:4]) - 1}{last[0][4:]}"), None)
        out.append({
            "iso3": iso, "name": name, "group": "OPEC" if iso in OPEC_MEMBERS else "OPEC+ partner",
            "period": last[0], "kbd": round(last[1]), "yoy_kbd": round(last[1] - yr) if yr else None,
            "history": s[-15:],
        })
    out.sort(key=lambda x: -x["kbd"])
    store.put("opec_production", out, source="EIA international data (crude incl. condensate)", latency="monthly, ~2 months lag")
