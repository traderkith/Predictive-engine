"""Conflict events near oil infrastructure, from GDELT (free, every 15 min).

GDELT codes every news report worldwide into events with coordinates.
We keep violent events (CAMEO roots 18-20) and seizures/blockades, then
colour them by distance to the nearest oil asset. GDELT is fast but noisy:
treat a single event as a lead, several events at one spot as a signal.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import re
import time
import zipfile

from ..classify import level_for_event
from ..explain import explain_event
from ..core import fetch, log, store
from ..geo import nearest_asset

LAST = "https://data.gdeltproject.org/gdeltv2/lastupdate.txt"
FILE = "https://data.gdeltproject.org/gdeltv2/{stamp}.export.CSV.zip"

CAMEO = {
    "180": "Unconventional violence", "181": "Abduction or hijacking", "182": "Physical assault",
    "183": "Bombing", "1831": "Suicide bombing", "1832": "Vehicle bombing", "1833": "Roadside bombing",
    "185": "Assassination", "186": "Assassination", "190": "Military force", "191": "Blockade",
    "192": "Occupation of territory", "193": "Small-arms fire", "194": "Artillery or tank fire",
    "195": "Air strike or drone strike", "1951": "Precision-guided strike", "1952": "Drone strike",
    "196": "Ceasefire violation", "200": "Mass violence", "201": "Mass expulsion", "202": "Mass killing",
    "203": "Ethnic cleansing", "204": "Weapons of mass destruction",
    "1711": "Property seizure", "1712": "Property destruction", "1721": "Restrictions imposed",
}
# words in the article address that tie a violent event to oil or to military action at sea
OIL_URL_WORDS = re.compile(r"(?<![a-z])(oil|crude|refiner(y|ies)?|tankers?|pipelines?|oil-?terminal|petroleum|"
                           r"gas-?field|oilfield|energy-?(facility|infrastructure)|shipping|vessels?|"
                           r"drones?|missiles?|airstrikes?|houthis?)(?![a-z])", re.I)
MAX_KM = 400
KEEP_HOURS = 48
_seen_files: set[str] = set()


def _title_from_url(url: str) -> str:
    slug = url.rstrip("/").split("/")[-1]
    slug = re.sub(r"\.(html?|php|aspx?)$", "", slug)
    slug = re.sub(r"[-_]+", " ", slug)
    slug = re.sub(r"\b\d{5,}\b", "", slug).strip()
    if len(slug) < 12 or slug.count(" ") < 2:
        return ""
    return slug[:1].upper() + slug[1:]


def parse_export(raw: bytes) -> list[dict]:
    z = zipfile.ZipFile(io.BytesIO(raw))
    name = z.namelist()[0]
    rows = csv.reader(io.TextIOWrapper(z.open(name), encoding="utf-8", errors="ignore"), delimiter="\t")
    out = []
    for r in rows:
        if len(r) < 61:
            continue
        root, code = r[28], r[26]
        if root not in ("18", "19", "20") and code not in ("1711", "1712", "191"):
            continue
        try:
            lat, lon = float(r[56]), float(r[57])
        except ValueError:
            continue
        asset, kind, km = nearest_asset(lon, lat)
        if km > MAX_KM:
            continue
        url = r[60]
        mentions = int(r[31] or 0)
        oil_words = bool(OIL_URL_WORDS.search(url))
        out.append({
            "id": r[0], "date_added": r[59], "code": code, "root": root,
            "what": CAMEO.get(code) or CAMEO.get(code[:3]) or "Violent event",
            "actor1": r[6].title(), "actor2": r[16].title(), "place": r[52],
            "country": r[53], "lat": lat, "lon": lon, "mentions": mentions,
            "tone": float(r[34] or 0), "url": url, "headline": _title_from_url(url),
            "near": asset, "near_kind": kind, "km": round(km),
            "level": level_for_event(km, root, mentions, oil_words),
        })
    return out


def _dedupe(events: list[dict]) -> list[dict]:
    best: dict[tuple, dict] = {}
    for e in events:
        k = (round(e["lat"], 1), round(e["lon"], 1), e["root"], e["url"])
        if k not in best or e["mentions"] > best[k]["mentions"]:
            best[k] = e
    return list(best.values())


def _stamps_back(latest: str, n: int) -> list[str]:
    t = dt.datetime.strptime(latest, "%Y%m%d%H%M%S")
    return [(t - dt.timedelta(minutes=15 * i)).strftime("%Y%m%d%H%M%S") for i in range(n)]


async def refresh_events() -> None:
    r = await fetch(LAST)
    m = re.search(r"/(\d{14})\.export\.CSV\.zip", r.text)
    if not m:
        raise RuntimeError("could not read GDELT lastupdate")
    first_run = not _seen_files
    stamps = _stamps_back(m.group(1), 32 if first_run else 4)  # 8 hours on start, then catch up
    current = list((store.get("events").data or {}).get("events", []))
    new = []
    for stamp in stamps:
        if stamp in _seen_files:
            continue
        try:
            z = await fetch(FILE.format(stamp=stamp), retries=2)
            new.extend(parse_export(z.content))
            _seen_files.add(stamp)
        except Exception as exc:  # noqa: BLE001 - a missing file is normal now and then
            log.debug("GDELT %s: %s", stamp, exc)
    cutoff = (dt.datetime.utcnow() - dt.timedelta(hours=KEEP_HOURS)).strftime("%Y%m%d%H%M%S")
    events = [e for e in _dedupe(current + new) if e["date_added"] >= cutoff]
    order = {"red": 0, "orange": 1, "green": 2}
    events.sort(key=lambda e: (order[e["level"]], -e["mentions"]))
    events = events[:600]
    for e in events:
        e["plain"] = explain_event(e["what"], e["near"], e["km"], e["level"])
    counts = {lvl: sum(1 for e in events if e["level"] == lvl) for lvl in order}
    store.put("events", {"events": events, "counts": counts, "as_of": m.group(1), "fetched": time.time()},
              source="GDELT 2.0 event files (violent events within 400 km of oil assets)", latency="15 min")
