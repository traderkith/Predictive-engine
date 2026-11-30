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


def seasonal_change(series: list[tuple[str, float]], last_date: dt.date) -> float | None:
    """Average change in the same week of the previous 5 years: what is 'normal'
    for this time of year (stocks normally fall in summer driving season, rise in spring)."""
    idx = {d: v for d, v in series}
    dates = [dt.date.fromisoformat(d) for d, _ in series]
    changes = []
    for y in range(1, 6):
        target = last_date.replace(year=last_date.year - y)
        near = [d for d in dates if abs((d - target).days) <= 3]
        if not near:
            continue
        d = near[0]
        prev = d - dt.timedelta(days=7)
        if prev.isoformat() in idx:
            changes.append(idx[d.isoformat()] - idx[prev.isoformat()])
    return round(statistics.mean(changes), 1) if len(changes) >= 3 else None


# For stocks: a draw (fall) is usually bullish. For production a rise is bearish.
BULLISH_WHEN_FALLS = {"crude", "cushing", "gasoline", "distillate"}


def verdict(name: str, change: float | None, normal: float | None, unit: str) -> dict:
    """Plain-language reading of one weekly number."""
    if change is None:
        return {}
    if name in BULLISH_WHEN_FALLS:
        m = change / 1000  # million barrels
        word = "draw" if change < 0 else "build"
        plain = f"Stocks {'fell' if change < 0 else 'rose'} {abs(m):.1f} million barrels (a {word})."
        surprise = None
        if normal is not None:
            surprise = round((change - normal) / 1000, 2)
            n = normal / 1000
            plain += f" Normal for this week of the year is a {'draw' if n < 0 else 'build'} of {abs(n):.1f} million."
        s = surprise if surprise is not None else m
        if s <= -1.0:
            bias, read = "bullish", "Less oil in storage than normal for the season: usually supports prices."
        elif s >= 1.0:
            bias, read = "bearish", "More oil in storage than normal for the season: usually weighs on prices."
        else:
            bias, read = "neutral", "About normal for the season: little effect on its own."
        return {"plain": plain, "bias": bias, "reading": read, "vs_normal_m": surprise, "word": word}
    if name == "production":
        bias = "bearish" if change > 50 else "bullish" if change < -50 else "neutral"
        return {"plain": f"US output {'rose' if change > 0 else 'fell'} {abs(change):.0f} thousand barrels a day.", "bias": bias,
                "reading": "More US oil is bearish, less is bullish. Weekly output is partly an EIA estimate, so small changes are noise."}
    if name == "refinery_util":
        return {"plain": f"Refineries ran at {change:+.1f} points versus last week.", "bias": "neutral",
                "reading": "Refineries buy crude to make fuel. High use (above ~90%) means strong crude demand; low use (maintenance in spring and autumn) means crude piles up."}
    if name == "spr":
        return {"plain": f"The government's emergency reserve changed by {change / 1000:+.1f} million barrels.", "bias": "neutral",
                "reading": "The Strategic Petroleum Reserve is not in the headline number. Big releases add supply (bearish); refilling adds demand (bullish)."}
    return {}


def parse_api_headline(title: str) -> dict:
    """Pull 'draw/build of X million barrels' out of an API headline, if it is there."""
    t = title.lower()
    m = re.search(r"(draw|build|decline|increase|rise|fall|drop|gain)\w*\s+(?:of\s+)?(?:about\s+)?([\d.]+)\s*(million|m\b|mb)", t) \
        or re.search(r"([\d.]+)\s*(million|m)\s*(?:barrels?|bbl)?\s*(draw|build|decline|increase|rise|fall|drop|gain)", t)
    if not m:
        return {"api_change_m": None}
    g = m.groups()
    word, num = (g[0], g[1]) if g[0][0].isalpha() else (g[2], g[0])
    try:
        val = float(num)
    except ValueError:
        return {"api_change_m": None}
    falls = word.startswith(("draw", "decline", "fall", "drop"))
    return {"api_change_m": -val if falls else val}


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
        "normal_change": seasonal_change(series, last_date),
        "five_year": five,
        "history": series[-260:],
    }


async def refresh_eia() -> None:
    out = {}
    for name, (sid, label, unit) in SERIES.items():
        s = await _series(sid)
        summ = summarise(s)
        out[name] = {"label": label, "unit": unit, "series_id": sid, **summ,
                     "verdict": verdict(name, summ.get("change"), summ.get("normal_change"), unit)}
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
        store.fail("opec_production", "Needs a free EIA key: paste it in the box on the Data sources tab.",
                   source="EIA international data", latency="monthly",
                   note="")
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
