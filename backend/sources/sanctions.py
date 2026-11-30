"""Sanctions: your curated list (data/sanctions.json, with end dates)
plus the latest US Treasury (OFAC) actions read live from its website."""
from __future__ import annotations

import datetime as dt
import html
import re

from ..core import fetch, load_json, store

OFAC = "https://ofac.treasury.gov/recent-actions"
OIL_RELEVANT = re.compile(r"iran|russia|venezuela|oil|petroleum|tanker|vessel|shipping|houthi|yemen|syria|"
                          r"iraq|libya|counter terrorism|price cap|shadow", re.I)


def parse_ofac(text: str) -> list[dict]:
    out = []
    for m in re.finditer(
        r'<a href="(/recent-actions/\d{8}[^"]*)"[^>]*>(.*?)</a>.*?(\w+ \d{1,2}, \d{4})', text, re.S
    ):
        href, title, date_s = m.groups()
        title = html.unescape(re.sub(r"<[^>]+>", "", title)).strip()
        try:
            date = dt.datetime.strptime(date_s, "%B %d, %Y").date().isoformat()
        except ValueError:
            continue
        out.append({"title": title, "date": date, "url": "https://ofac.treasury.gov" + href,
                    "oil_relevant": bool(OIL_RELEVANT.search(title))})
    return out


def programs(today: dt.date | None = None) -> list[dict]:
    today = today or dt.date.today()
    out = []
    for p in load_json("sanctions.json")["programs"]:
        p = dict(p)
        if p.get("end_date"):
            days = (dt.date.fromisoformat(p["end_date"]) - today).days
            p["days_left"] = days
            p["status"] = "expired or renewed: update the date" if days < 0 else f"renewal due in {days} days"
        else:
            p["days_left"] = None
            p["status"] = "open-ended"
        out.append(p)
    out.sort(key=lambda p: (p["days_left"] is None, p["days_left"] if p["days_left"] is not None else 0))
    return out


def country_pressure(progs: list[dict]) -> dict[str, str]:
    """Worst impact level per country, for shading the map."""
    order = {"red": 3, "orange": 2, "green": 1}
    out: dict[str, str] = {}
    for p in progs:
        for c in p["countries"]:
            if order[p["impact"]] > order.get(out.get(c, ""), 0):
                out[c] = p["impact"]
    return out


async def refresh_ofac() -> None:
    r = await fetch(OFAC, headers={"User-Agent": "Mozilla/5.0"})
    store.put("ofac", parse_ofac(r.text), source="US Treasury OFAC recent actions", latency="hours")
